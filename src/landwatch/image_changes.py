"""Image-only experimental change detector. No building labels or ownership inputs."""
import numpy as np
from scipy import ndimage as ndi
from skimage.registration import phase_cross_correlation

PARAMETERS = {'rgb_delta': 18, 'texture_gain': 2.5, 'minimum_pixels': 9,
              'maximum_shift_pixels': 3, 'maximum_component_pixels': 2500}


def detect(before, after, valid, match_sharpness=False):
    """Return registered before, candidate mask and diagnostics from RGB only.

    Construction candidates combine radiometric change with newly visible local
    structure. They are not semantic building classifications or probabilities.
    """
    before = before.astype(np.float32)
    after = after.astype(np.float32)
    valid = ndi.binary_erosion(valid, iterations=4)
    if valid.mean() < .5:
        raise ValueError('Too little shared imagery for image-only analysis')
    gray_a, gray_b = before.mean(2), after.mean(2)
    high_a = (gray_a-ndi.gaussian_filter(gray_a, 4))*valid
    high_b = (gray_b-ndi.gaussian_filter(gray_b, 4))*valid
    shift, _, _ = phase_cross_correlation(high_b, high_a, upsample_factor=10,
                                         normalization=None)
    if np.max(np.abs(shift)) > PARAMETERS['maximum_shift_pixels']:
        raise ValueError('Image displacement exceeds the presentation registration limit')
    registered = ndi.shift(before, (*shift, 0), order=1, mode='nearest')
    valid &= ndi.shift(valid, shift, order=0, mode='constant', cval=0)
    normalized = registered.copy()
    blur = {'before_sigma': 0.0, 'after_sigma': 0.0}
    if match_sharpness:
        # Different monthly mosaics can have different effective sharpness.
        # Match analysis detail to the softer observation; never invent pixels.
        def detail(array):
            gray = array.mean(2)
            return float(np.percentile(np.abs(gray-ndi.gaussian_filter(gray, 1))[valid], 80))

        levels = [detail(normalized), detail(after)]
        target = min(levels)
        if target > 0:
            for index, array in enumerate((normalized, after)):
                if levels[index] <= target*1.15:
                    continue
                choices = [(0.0, array, levels[index])]
                for sigma in (.4, .7, 1.0, 1.4):
                    candidate = ndi.gaussian_filter(array, (sigma, sigma, 0))
                    choices.append((sigma, candidate, detail(candidate)))
                sigma, matched, _ = min(choices, key=lambda c: abs(c[2]-target))
                blur['before_sigma' if index == 0 else 'after_sigma'] = sigma
                if index == 0:
                    normalized = matched
                else:
                    after = matched
    # Robust shared percentiles correct broad illumination without looking at labels.
    for band in range(3):
        lo_a, hi_a = np.percentile(normalized[..., band][valid], [10, 90])
        lo_b, hi_b = np.percentile(after[..., band][valid], [10, 90])
        normalized[..., band] = ((normalized[..., band]-lo_a) *
                                 (hi_b-lo_b)/max(hi_a-lo_a, 1) + lo_b)
    gray_a, gray_b = normalized.mean(2), after.mean(2)

    def texture(gray):
        mean = ndi.uniform_filter(gray, 5)
        return np.sqrt(np.maximum(ndi.uniform_filter(gray*gray, 5)-mean*mean, 0))

    ta, tb = texture(gray_a), texture(gray_b)
    delta = np.mean(np.abs(after-normalized), axis=2)
    mask = valid & (delta >= PARAMETERS['rgb_delta']) & (
        tb-ta >= PARAMETERS['texture_gain']) & (tb >= 5)
    mask = ndi.binary_closing(mask, iterations=1) & valid
    labels, count = ndi.label(mask)
    sizes = np.bincount(labels.ravel())
    keep = (sizes >= PARAMETERS['minimum_pixels']) & (
        sizes <= PARAMETERS['maximum_component_pixels'])
    keep[0] = False
    mask = keep[labels]
    score = delta * np.maximum(tb-ta, 0)
    return np.clip(registered, 0, 255).astype(np.uint8), mask, score, {
        'registration_shift_yx_pixels': shift.tolist(), 'valid_fraction': float(valid.mean()),
        'raw_components': int(count), 'parameters': PARAMETERS,
        **({'analysis_sharpness_matching': blur} if match_sharpness else {}),
        'method': 'RGB normalization + temporal difference + local texture gain + connected components',
        'accuracy': 'Not independently evaluated; construction candidates, not confirmed buildings',
    }
