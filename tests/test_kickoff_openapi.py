"""Check the success schemas used to generate the Track 1 browser client."""

from app.main import app


def test_browser_response_schemas() -> None:
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    for path, method, code, model, fields in (
        (
            "/api/auth/session",
            "get",
            "200",
            "SessionResponse",
            {"user", "csrf_token", "connections"},
        ),
        (
            "/api/connections/{provider}",
            "delete",
            "200",
            "DisconnectResponse",
            {"status", "provider_revocation"},
        ),
        (
            "/api/auth/deletion-request",
            "post",
            "202",
            "DeletionRequestResponse",
            {"status", "revocation_unconfirmed"},
        ),
        ("/api/runs", "post", "201", "StartRunResponse", {"run_id"}),
    ):
        content = spec["paths"][path][method]["responses"][code]["content"]
        assert (
            content["application/json"]["schema"]["$ref"]
            == f"#/components/schemas/{model}"
        )
        assert set(schemas[model]["required"]) == fields

    session = schemas["SessionResponse"]["properties"]
    assert session["user"]["$ref"] == "#/components/schemas/SessionUser"
    assert set(schemas["SessionUser"]["properties"]) == {"id"}
    assert (
        session["connections"]["items"]["$ref"]
        == "#/components/schemas/ProviderConnection"
    )
    assert set(schemas["ProviderConnection"]["required"]) == {
        "provider",
        "status",
        "account_label",
        "target_label",
    }
    assert schemas["StartRunResponse"]["properties"]["run_id"]["format"] == "uuid"
