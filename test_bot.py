"""
Tests for GitHub Follower Bot
Run: python -m pytest test_bot.py -v
"""

import pytest
from unittest.mock import patch, mock_open, MagicMock
import sys
import os

os.environ['GITHUB_USER'] = 'test_user'
os.environ['PERSONAL_GITHUB_TOKEN'] = 'test_token'

import bot


class TestUtilityFunctions:
    """Test utility functions."""
    
    def test_read_file_exists(self):
        with patch('os.path.exists', return_value=True):
            with patch('builtins.open', mock_open(read_data='test_content')):
                assert bot.read_file('test.txt') == 'test_content'
    
    def test_read_file_not_found(self):
        with patch('os.path.exists', return_value=False):
            assert bot.read_file('nonexistent.txt') == ''
    
    def test_write_file(self):
        mock = mock_open()
        with patch('builtins.open', mock):
            bot.write_file('test.txt', 'content')
            mock().write.assert_called_once_with('content')
    
    def test_append_to_file(self):
        mock = mock_open()
        with patch('builtins.open', mock):
            bot.append_to_file('test.txt', 'user')
            mock().write.assert_called_once_with('user\n')
    
    def test_load_followed_users(self):
        with patch('os.path.exists', return_value=True):
            with patch('builtins.open', mock_open(read_data='user1\nuser2\n')):
                users = bot.load_followed_users()
                assert users == {'user1', 'user2'}
    
    def test_load_state_exists(self):
        with patch('os.path.exists', return_value=True):
            with patch('builtins.open', mock_open(read_data='{"last_checked": "user1", "total_followed": 42}')):
                state = bot.load_state()
                assert state['last_checked'] == 'user1'
                assert state['total_followed'] == 42
    
    def test_load_state_not_found(self):
        with patch('os.path.exists', return_value=False):
            state = bot.load_state()
            assert state['last_checked'] == ''
            assert state['total_followed'] == 0
    
    def test_save_state(self):
        mock = mock_open()
        with patch('builtins.open', mock):
            bot.save_state('user1', 42)
            mock.assert_called_once_with('state.json', 'w')


class TestGetNewFollowers:
    """Test get_new_followers function."""
    
    def test_with_last_checked(self):
        all_followers = ['new1', 'new2', 'existing', 'old']
        result = bot.get_new_followers('existing', all_followers)
        assert result == ['new1', 'new2']
    
    def test_last_checked_not_found(self):
        all_followers = ['user1', 'user2']
        result = bot.get_new_followers('unknown', all_followers)
        assert result == all_followers
    
    def test_empty_last_checked(self):
        all_followers = ['user1', 'user2']
        result = bot.get_new_followers('', all_followers)
        assert result == all_followers
    
    def test_none_last_checked(self):
        all_followers = ['user1', 'user2']
        result = bot.get_new_followers(None, all_followers)
        assert result == all_followers


class TestGitHubAPI:
    """Test GitHub API functions."""
    
    @patch('bot.requests.get')
    def test_fetch_followers_success(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = [{'login': 'user1'}, {'login': 'user2'}]
        mock_get.return_value = mock_response
        
        result = bot.fetch_followers(page=1)
        assert len(result) == 2
        assert result[0]['login'] == 'user1'
    
    @patch('bot.requests.get')
    def test_fetch_followers_error(self, mock_get):
        from requests import HTTPError
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.raise_for_status.side_effect = HTTPError("Not found")
        mock_get.return_value = mock_response
        
        result = bot.fetch_followers(page=1)
        assert result == []
    
    @patch('bot.requests.put')
    def test_follow_user_success(self, mock_put):
        mock_response = MagicMock()
        mock_response.status_code = 204
        mock_put.return_value = mock_response
        
        assert bot.follow_user('testuser') is True
    
    @patch('bot.requests.put')
    def test_follow_user_not_found(self, mock_put):
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_put.return_value = mock_response
        
        assert bot.follow_user('nonexistent') is False
    
    @patch('bot.requests.put')
    def test_follow_user_unauthorized(self, mock_put):
        mock_response = MagicMock()
        mock_response.status_code = 401
        mock_put.return_value = mock_response
        
        assert bot.follow_user('testuser') is False
    
    @patch('bot.requests.get')
    def test_check_rate_limit(self, mock_get):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'resources': {'core': {'remaining': 100, 'reset': 1234567890}}
        }
        mock_get.return_value = mock_response
        
        remaining, reset = bot.check_rate_limit()
        assert remaining == 100
        assert reset == 1234567890


class TestRateLimitHandling:
    """Test rate limit handling."""
    
    def test_handle_rate_limit_403(self):
        mock_response = MagicMock()
        mock_response.status_code = 403
        mock_response.text = 'rate limit exceeded'
        mock_response.headers = {'X-RateLimit-Reset': str(int(time.time()) + 1)}
        
        with patch('time.sleep'):
            result = bot.handle_rate_limit(mock_response)
            assert result is True
    
    def test_handle_rate_limit_429(self):
        mock_response = MagicMock()
        mock_response.status_code = 429
        mock_response.headers = {'Retry-After': '1'}
        
        with patch('time.sleep'):
            result = bot.handle_rate_limit(mock_response)
            assert result is True
    
    def test_handle_rate_limit_no_limit(self):
        mock_response = MagicMock()
        mock_response.status_code = 200
        
        result = bot.handle_rate_limit(mock_response)
        assert result is False


import time

if __name__ == '__main__':
    pytest.main([__file__, '-v'])
