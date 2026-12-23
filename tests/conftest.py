"""테스트가 실제 DNS나 외부 네트워크에 의존하지 않게 한다."""

import ipaddress
import socket

import pytest

_REAL_GETADDRINFO = socket.getaddrinfo


@pytest.fixture(autouse=True)
def offline_dns(monkeypatch):
    """호스트 이름은 공용 IP로, IP 리터럴과 localhost는 실제 조회 결과로 둔다.

    resolver의 내부망 차단 검사가 테스트에서 실제 DNS 조회를 하지 않게 한다.
    """

    def fake_getaddrinfo(host, *args, **kwargs):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            if host == "localhost":
                return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("127.0.0.1", 0))]
            return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 0))]
        return _REAL_GETADDRINFO(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
