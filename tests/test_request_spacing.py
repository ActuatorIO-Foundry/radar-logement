from email.message import Message
import unittest
from unittest.mock import Mock, patch

from radar import public_http as net


class RequestSpacingTests(unittest.TestCase):
    def test_next_page_waits_and_is_requested_after_the_publishers_delay(self):
        host = 'www.fides-immobilier.com'
        for status, retry_after, expected in [(403, None, 4), (503, None, 4), (429, '12', 12), (429, None, 900)]:
            with self.subTest(status=status, retry_after=retry_after):
                headers = Message()
                if retry_after:
                    headers['Retry-After'] = retry_after
                client = Mock()
                client.getresponse.side_effect = [Mock(status=status, headers=headers), Mock(status=404, headers=Message())]
                with patch.dict(net._NEXT, {host: 0}), patch.object(net.time, 'monotonic', return_value=100), \
                     patch.object(net.time, 'sleep') as sleep, patch.object(net, '_connection', return_value=client):
                    first = net._request('https://' + host + '/a', 100, delay=4)
                    second = net._request('https://' + host + '/b', 100, delay=4)
                self.assertEqual((first.status, second.status), (status, 404))
                self.assertEqual([c.args[1] for c in client.request.call_args_list], ['/a', '/b'])
                sleep.assert_called_once_with(expected)
