"""Compatibility entry point for the current presentation acceptance journey."""
from unittest.mock import patch

from verify_monthly import run

if __name__ == '__main__':
    with patch('requests.sessions.Session.request', side_effect=AssertionError('Offline: HTTP forbidden')):
        run()
