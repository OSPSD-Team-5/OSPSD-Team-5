import httpx
import pytest

from scripts.verify_hosting_routes import inspect_routes, main, public_origin

INDEX = b"<html>fixture</html>"


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.com",
        "https://example.com/api",
        "https://name:secret@example.com",
        "https://example.com?q=1",
        "https://example.com/#fragment",
    ],
)
def test_invalid_origin(origin: str) -> None:
    with pytest.raises(ValueError):
        public_origin(origin)


def test_read_only_probe_and_no_credential_replay() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET"
        assert "cookie" not in request.headers
        assert "authorization" not in request.headers
        if request.url.path in {"/", "/connections"}:
            return httpx.Response(
                200,
                content=INDEX,
                headers={
                    "Content-Type": "text/html",
                    "Set-Cookie": "__session=fixture; Path=/",
                },
            )
        return httpx.Response(
            401 if request.url.path.endswith("session") else 404,
            json={"detail": "fixture"},
            headers={"Cache-Control": "private, no-store"},
        )

    with httpx.Client(
        transport=httpx.MockTransport(handler),
        headers={"Authorization": "must-not-forward"},
        auth=httpx.BasicAuth("must-not-forward", "fixture"),
        cookies={"__session": "must-not-forward"},
    ) as client:
        report = inspect_routes("https://example.com", INDEX, client)
    assert report["result"] == "passed"
    assert len(requests) == 5


@pytest.mark.parametrize(
    "failure", ["spa", "redirect", "cache", "wrong-index", "transport"]
)
def test_routing_failures_are_not_success(failure: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "transport":
            raise httpx.ConnectError("private response must not be echoed")
        if failure == "redirect":
            return httpx.Response(302, headers={"Location": "https://other.example"})
        if request.url.path in {"/", "/connections"}:
            return httpx.Response(
                200,
                content=b"wrong" if failure == "wrong-index" else INDEX,
                headers={"Content-Type": "text/html"},
            )
        if failure == "spa":
            return httpx.Response(
                200, content=INDEX, headers={"Content-Type": "text/html"}
            )
        return httpx.Response(
            401 if request.url.path.endswith("session") else 404,
            json={"detail": "fixture"},
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        report = inspect_routes("https://example.com", INDEX, client)
    assert report["result"] == "failed"
    assert "private response" not in str(report)


def test_no_execute_does_not_contact_host(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "sys.argv",
        ["probe", "--origin", "https://example.com", "--index-file", "missing.html"],
    )

    def forbidden_client(*args: object, **kwargs: object) -> None:
        raise AssertionError("No HTTP client should be created")

    monkeypatch.setattr(httpx, "Client", forbidden_client)
    assert main() == 1
    assert '"result": "blocked"' in capsys.readouterr().out
