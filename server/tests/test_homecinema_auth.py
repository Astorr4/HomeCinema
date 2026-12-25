import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode

import homecinema_auth
import homecinema_config


LOCAL = "https://cinema.home.arpa"
PUBLIC = "https://cinema.example.test"
PUBLIC_HOST = "cinema.example.test"


class PublicAccessTest(unittest.TestCase):
    def setUp(self):
        config = patch.multiple(homecinema_config, ORIGIN=LOCAL, PUBLIC_ORIGIN=PUBLIC)
        config.start()
        self.addCleanup(config.stop)
        self.handler = homecinema_auth.Handler.__new__(homecinema_auth.Handler)
        self.handler.server = Mock()
        self.handler.server.access.session.return_value = True
        self.handler.send = Mock()

    def test_login_accepts_public_origin_only_on_its_host(self):
        self.handler.path = homecinema_auth.LOGIN
        self.handler.body = Mock(return_value=urlencode({"password": "valid-password"}))
        self.handler.login = Mock()
        for host, origin in ((PUBLIC_HOST, PUBLIC), ("cinema.home.arpa", LOCAL)):
            with self.subTest(host=host, origin=origin):
                self.handler.headers = {"X-HomeCinema-Host": host, "Origin": origin}
                self.handler.do_POST()
                self.handler.login.assert_called_once_with({"password": ["valid-password"]})
                self.handler.login.reset_mock()

        for host, origin in ((PUBLIC_HOST, LOCAL), (PUBLIC_HOST, "https://unrelated.test"),
                             ("unrelated.test", "https://unrelated.test")):
            with self.subTest(host=host, origin=origin):
                self.handler.headers = {"X-HomeCinema-Host": host, "Origin": origin}
                self.handler.do_POST()
                self.handler.send.assert_called_once_with(403)
                self.handler.send.reset_mock()
                self.handler.login.assert_not_called()

    def test_public_page_offers_its_own_android_address(self):
        self.handler.headers = {"X-HomeCinema-Host": PUBLIC_HOST}
        self.handler.server.access.session_token.return_value = ""
        self.handler.server.access.valid_session.return_value = False
        self.handler.page = Mock()
        self.handler.login_page("/")
        self.assertIn("homecinema://connect?" + urlencode({"server": PUBLIC}),
                      self.handler.page.call_args.args[1])

    def test_authenticated_media_post_matches_request_origin(self):
        self.handler.headers = {"X-HomeCinema-Host": PUBLIC_HOST, "Origin": PUBLIC,
                                "X-Original-Method": "POST", "X-Original-URI": homecinema_auth.MEDIA}
        self.handler.verify()
        self.handler.send.assert_called_once_with(204)

        self.handler.send.reset_mock()
        self.handler.headers["Origin"] = LOCAL
        self.handler.verify()
        self.handler.send.assert_called_once_with(401)
