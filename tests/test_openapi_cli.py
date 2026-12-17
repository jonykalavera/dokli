"""OpenAPI CLI tests."""

from inspect import Parameter

import pytest

from dokli.config import ConnectionConfig
from dokli.openapi_cli import APIRequest, HTTPMethod, _api_command_factory, _safe_param_name


class TestHTTPMethod:
    """HTTP method enumeration tests."""

    def test_parses_all_standard_methods(self):
        """We expect every standard HTTP method to be representable."""
        for method in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"):
            assert HTTPMethod(method).value == method


class TestSafeParamName:
    """Safe parameter name tests."""

    def test_keeps_valid_names(self):
        """We expect valid names to be unchanged."""
        assert _safe_param_name("projectId") == "project_id"
        assert _safe_param_name("tail") == "tail"

    def test_prefixes_reserved_keywords(self):
        """We expect reserved words to be prefixed."""
        assert _safe_param_name("from") == "p_from"
        assert _safe_param_name("to") == "to"

    def test_sanitizes_invalid_characters(self):
        """We expect invalid characters to be replaced."""
        assert _safe_param_name("app-name") == "app_name"


class TestAPIClICommand:
    """Generated API command signature tests."""

    def _connection(self) -> ConnectionConfig:
        return ConnectionConfig(name="test-env", url="https://example.com", api_key="x" * 64)

    @pytest.mark.parametrize("types", [["string", "null"], ["null", "string"]])
    def test_nullable_schema_type_registers_parameter(self, types):
        """Nullable OpenAPI 3.1 types must not break command registration."""
        request = APIRequest(route="/server.one", params=[{"name": "serverId", "schema": {"type": types}}])
        command = _api_command_factory(self._connection(), request)
        assert command.__signature__.parameters["server_id"].annotation is str

    def test_required_params_stay_positional(self):
        """We expect required params to be positional arguments (no default)."""
        request = APIRequest(
            route="/docker.getContainersByAppNameMatch",
            params=[{"name": "appName", "in": "query", "required": True, "schema": {"type": "string"}}],
        )
        command = _api_command_factory(self._connection(), request)
        param = command.__signature__.parameters["app_name"]
        assert param.default is Parameter.empty

    def test_optional_params_become_flags(self):
        """We expect optional params to be --flag options defaulting to None."""
        request = APIRequest(
            route="/docker.getContainersByAppNameMatch",
            params=[
                {"name": "appType", "in": "query", "schema": {"type": "string"}},
                {"name": "appName", "in": "query", "required": True, "schema": {"type": "string"}},
            ],
        )
        command = _api_command_factory(self._connection(), request)
        app_type = command.__signature__.parameters["app_type"]
        app_name = command.__signature__.parameters["app_name"]
        assert app_type.default is None
        assert app_name.default is Parameter.empty

    def test_json_output_stays_parseable_with_newlines(self, mocker, capsys):
        """We expect json output to keep embedded newlines escaped (issue #107)."""
        import json

        import httpx
        from dokli.api_client import APIClient
        from dokli.openapi_cli import run_command

        payload = {"name": "web", "env": "A=1\nB=2\nTOKEN=secret"}
        mocker.patch(
            "dokli.openapi_cli.run_command",
            return_value=httpx.Response(200, json=payload),
        )
        request = APIRequest(route="/compose.one", params=[{"name": "composeId", "in": "query", "required": True}])
        command = _api_command_factory(self._connection(), request)
        command(format="json", compose_id="c1")
        out = capsys.readouterr().out
        # show_secrets defaults to False, so every env value is redacted.
        assert json.loads(out)["name"] == "web"
        assert json.loads(out)["env"] == "A=***\nB=***\nTOKEN=***"

    def test_show_env_reveals_only_listed_keys(self, mocker, capsys):
        """We expect --show-env to keep only the listed env values in plain text."""
        import json

        import httpx

        from dokli.openapi_cli import run_command

        payload = {"name": "web", "env": "A=1\nB=2\nTOKEN=secret"}
        mocker.patch(
            "dokli.openapi_cli.run_command",
            return_value=httpx.Response(200, json=payload),
        )
        request = APIRequest(route="/compose.one", params=[{"name": "composeId", "in": "query", "required": True}])
        command = _api_command_factory(self._connection(), request)
        command(format="json", compose_id="c1", show_env="A, B")
        out = capsys.readouterr().out
        assert json.loads(out)["env"] == "A=1\nB=2\nTOKEN=***"

    def test_masked_values_emit_stderr_hint(self, mocker, capsys):
        """We expect a --show-env/--show-secrets hint on stderr when values are masked."""
        import httpx

        from dokli.openapi_cli import run_command

        payload = {"name": "web", "env": "GH_PAT=github_pat_abc\nREDIS_PASS=hunter2\nNODE_ENV=prod"}
        mocker.patch(
            "dokli.openapi_cli.run_command",
            return_value=httpx.Response(200, json=payload),
        )
        request = APIRequest(route="/compose.one", params=[{"name": "composeId", "in": "query", "required": True}])
        command = _api_command_factory(self._connection(), request)
        command(format="json", compose_id="c1")
        err = capsys.readouterr().err
        assert "--show-env" in err
        assert "--show-secrets" in err
        assert "3" in err

    def test_json_indent_validates_range(self, mocker):
        """We expect out-of-range --indent to be rejected."""
        import httpx

        import typer

        from dokli.openapi_cli import run_command

        mocker.patch(
            "dokli.openapi_cli.run_command",
            return_value=httpx.Response(200, json={"name": "web"}),
        )
        request = APIRequest(route="/compose.one", params=[{"name": "composeId", "in": "query", "required": True}])
        command = _api_command_factory(self._connection(), request)
        with pytest.raises(typer.BadParameter):
            command(format="json", indent=99, compose_id="c1")

    def test_fields_filters_json_output(self, mocker, capsys):
        """We expect --fields to keep only the requested top-level keys."""
        import json

        import httpx

        from dokli.openapi_cli import run_command

        mocker.patch(
            "dokli.openapi_cli.run_command",
            return_value=httpx.Response(200, json={"id": "c1", "name": "web", "description": "x"}),
        )
        request = APIRequest(route="/compose.one", params=[{"name": "composeId", "in": "query", "required": True}])
        command = _api_command_factory(self._connection(), request)
        command(format="json", fields="id, name", compose_id="c1")
        out = capsys.readouterr().out
        assert json.loads(out) == {"id": "c1", "name": "web"}
