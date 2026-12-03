"""One endpoint per Ollama: a duplicate provider folds into the named one, and the list shows one row.

GM 11/29: Settings > Endpoints listed ``providers.ollama`` ("Ollama (ILUM local)") and
``providers.ollama-launch`` ("Ollama", written by ``ollama launch hermes``) as two rows for the
same ``http://127.0.0.1:11434/v1``. The fold merges a provider whose URL *and* credentials match
an existing one; two endpoints with different credentials stay separate.
"""

from __future__ import annotations

OLLAMA_URL = "http://127.0.0.1:11434/v1"


def _client(config_patch):
    from starlette.testclient import TestClient

    from hermes_cli.config import load_config, save_config
    from hermes_cli.web_server import _SESSION_HEADER_NAME, _SESSION_TOKEN, app

    cfg = load_config()
    cfg.update(config_patch)
    save_config(cfg)
    client = TestClient(app)
    client.headers[_SESSION_HEADER_NAME] = _SESSION_TOKEN
    return client


def _duplicate_pair_model_config():
    return {
        "model": {"provider": "ollama", "default": "architect:v8-5-9b", "base_url": OLLAMA_URL},
        "providers": {
            "ollama": {
                "name": "Ollama (ILUM local)",
                "base_url": OLLAMA_URL,
                "discover_models": True,
                "model": "architect:v8-5-9b",
                "models": {"architect:v8-5-9b": {}},
            },
            "ollama-launch": {
                "name": "Ollama",
                "base_url": OLLAMA_URL,
                "discover_models": True,
                "models": {"solara:candidate-20261127": {}},
            },
        },
    }


class TestEndpointsList:
    def test_duplicate_ollama_providers_show_one_row(self, _isolate_hermes_home):
        client = _client(_duplicate_pair_model_config())

        response = client.get("/api/providers/custom-endpoints")

        assert response.status_code == 200
        endpoints = response.json()["endpoints"]
        rows = [row for row in endpoints if row["base_url"].rstrip("/") == OLLAMA_URL]
        assert len(rows) == 1, rows
        row = rows[0]
        # The user's named provider survives, not the launcher's generic "Ollama".
        assert row["id"] == "ollama"
        assert row["name"] == "Ollama (ILUM local)"
        # Nothing the donor offered is lost from the picker.
        assert "architect:v8-5-9b" in row["models"]
        assert "solara:candidate-20261127" in row["models"]
        # Never two "Active" rows.
        assert [r["id"] for r in endpoints if r["is_current"]] == ["ollama"]

    def test_same_url_different_api_keys_stay_separate(self, _isolate_hermes_home):
        config = _duplicate_pair_model_config()
        config["providers"]["ollama"]["key_env"] = "HERMES_CUSTOM_OLLAMA_API_KEY"
        config["providers"]["ollama-launch"]["key_env"] = "HERMES_CUSTOM_OLLAMA_LAUNCH_API_KEY"

        client = _client(config)

        endpoints = client.get("/api/providers/custom-endpoints").json()["endpoints"]
        rows = [row for row in endpoints if row["base_url"].rstrip("/") == OLLAMA_URL]
        assert sorted(row["id"] for row in rows) == ["ollama", "ollama-launch"]

    def test_same_url_one_with_a_key_stays_separate(self, _isolate_hermes_home):
        config = _duplicate_pair_model_config()
        config["providers"]["ollama-launch"]["key_env"] = "HERMES_CUSTOM_OLLAMA_LAUNCH_API_KEY"

        client = _client(config)

        endpoints = client.get("/api/providers/custom-endpoints").json()["endpoints"]
        rows = [row for row in endpoints if row["base_url"].rstrip("/") == OLLAMA_URL]
        assert sorted(row["id"] for row in rows) == ["ollama", "ollama-launch"]

    def test_endpoint_without_its_own_model_reports_the_route_model(self, _isolate_hermes_home):
        # The GM's screenshot: the entry carries no model of its own, the form fell back to a
        # placeholder that read like a value. The row must name the model the route actually uses.
        config = _duplicate_pair_model_config()
        config["providers"] = {"ollama": {"name": "Ollama (ILUM local)", "base_url": OLLAMA_URL,
                                          "discover_models": True}}

        client = _client(config)

        endpoints = client.get("/api/providers/custom-endpoints").json()["endpoints"]
        row = next(row for row in endpoints if row["id"] == "ollama")
        assert row["model"] == "architect:v8-5-9b"
        assert row["models"][0] == "architect:v8-5-9b"


class TestFold:
    def test_fold_merges_launcher_duplicate_into_named_provider(self):
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["model"]["provider"] = "ollama-launch"

        lines = fold_duplicate_providers(config)

        assert list(config["providers"]) == ["ollama"]
        survivor = config["providers"]["ollama"]
        assert survivor["name"] == "Ollama (ILUM local)"
        assert set(survivor["models"]) == {"architect:v8-5-9b", "solara:candidate-20261127"}
        # A route naming the folded key follows it to the survivor.
        assert config["model"]["provider"] == "ollama"
        assert len(lines) == 1
        assert "ollama-launch" in lines[0] and "ollama" in lines[0]

    def test_fold_refuses_a_different_url(self):
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["providers"]["ollama-launch"]["base_url"] = "http://127.0.0.1:11435/v1"

        assert fold_duplicate_providers(config) == []
        assert sorted(config["providers"]) == ["ollama", "ollama-launch"]

    def test_fold_refuses_a_different_credential(self):
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["providers"]["ollama"]["api_key"] = "first-account-key"
        config["providers"]["ollama-launch"]["api_key"] = "second-account-key"

        assert fold_duplicate_providers(config) == []
        assert sorted(config["providers"]) == ["ollama", "ollama-launch"]

    def test_fold_is_idempotent(self):
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        fold_duplicate_providers(config)
        snapshot = {"providers": dict(config["providers"]), "model": dict(config["model"])}

        assert fold_duplicate_providers(config) == []
        assert config["providers"] == snapshot["providers"]
        assert config["model"] == snapshot["model"]

    def test_fold_treats_trailing_slash_and_case_as_the_same_url(self):
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["providers"]["ollama-launch"]["base_url"] = "HTTP://127.0.0.1:11434/v1/"

        assert len(fold_duplicate_providers(config)) == 1
        assert list(config["providers"]) == ["ollama"]

    def test_fold_keeps_a_list_shaped_survivor_catalogue(self):
        # `providers.<key>.models` may be a plain list of ids or [{id: ...}] rows, and the boot
        # migration reads the raw file, so a list reaches the fold. The survivor's own models must
        # not be dropped when the donor spells its catalogue as a mapping.
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["providers"]["ollama"]["models"] = ["architect:v8-5-9b", "solara:curated-20261101"]

        fold_duplicate_providers(config)

        models = config["providers"]["ollama"]["models"]
        assert set(models) == {
            "architect:v8-5-9b", "solara:curated-20261101", "solara:candidate-20261127"}

    def test_fold_merges_a_list_shaped_donor_catalogue(self):
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["providers"]["ollama-launch"]["models"] = [
            "solara:candidate-20261127", {"id": "qwen3:8b", "context_length": 8192}]

        fold_duplicate_providers(config)

        models = config["providers"]["ollama"]["models"]
        assert set(models) == {"architect:v8-5-9b", "solara:candidate-20261127", "qwen3:8b"}
        assert models["qwen3:8b"]["context_length"] == 8192

    def test_fold_retargets_delegation_routes(self):
        # Subagents route through top-level `delegation.*`; a fold that leaves those naming the
        # deleted key hands every child an unknown provider.
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["delegation"] = {
            "provider": "ollama-launch",
            "fallback_providers": [{"provider": "ollama-launch", "model": "solara:candidate-20261127"}],
            "backends": {"model_map": {"options": [
                {"name": "fast", "provider": "ollama-launch", "model": "qwen3:8b"}]}},
        }

        fold_duplicate_providers(config)

        delegation = config["delegation"]
        assert delegation["provider"] == "ollama"
        assert delegation["fallback_providers"][0]["provider"] == "ollama"
        assert delegation["backends"]["model_map"]["options"][0]["provider"] == "ollama"

    def test_fold_retargets_cron_routes_and_leaves_the_scheduler_plugin_alone(self):
        # `cron.model_provider` and a job's own `provider` pin an inference provider by key, so a
        # fold that leaves them naming the deleted key stops every cron run with AuthError. The
        # sibling `cron.provider` names the SCHEDULER plugin (built-in ticker, chronos), never an
        # endpoint, so it must stay byte-identical even when it reads like a provider key.
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        config = _duplicate_pair_model_config()
        config["cron"] = {
            "provider": "chronos",
            "model_provider": "ollama-launch",
            "jobs": [
                {"id": "j1", "provider": "ollama-launch", "model": "solara:candidate-20261127"},
                {"id": "j2", "provider": "deepseek", "model": "deepseek-chat"},
                {"id": "j3", "model": "architect:v8-5-9b"},
            ],
        }

        fold_duplicate_providers(config)

        cron = config["cron"]
        assert cron["model_provider"] == "ollama"
        assert [job.get("provider") for job in cron["jobs"]] == ["ollama", "deepseek", None]
        assert cron["provider"] == "chronos"

    def test_fold_tolerates_a_cron_section_without_a_job_list(self):
        from hermes_cli.endpoint_dedupe import fold_duplicate_providers

        for cron in (None, {}, {"model_provider": None, "jobs": "not-a-list"},
                     {"jobs": [None, 3, {"id": "j1"}]}):
            config = _duplicate_pair_model_config()
            config["cron"] = cron

            assert len(fold_duplicate_providers(config)) == 1
            assert config["cron"] == cron


class TestDoctor:
    """`hermes doctor` names the duplicate and `--fix` folds it, on the raw config file."""

    YAML = (
        "model:\n  provider: ollama\n  default: architect:v8-5-9b\n"
        "providers:\n"
        "  ollama:\n    name: Ollama (ILUM local)\n    base_url: http://127.0.0.1:11434/v1\n"
        "    model: architect:v8-5-9b\n"
        "  ollama-launch:\n    name: Ollama\n    base_url: http://127.0.0.1:11434/v1\n"
    )

    def _run(self, config_path, should_fix):
        import contextlib
        import io

        from hermes_cli import doctor_config

        finding = doctor_config.Finding()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            doctor_config._drift_duplicate_endpoints(finding, should_fix, config_path)
        return buf.getvalue(), finding

    def test_doctor_names_both_keys_without_fix(self, tmp_path):
        config_path = tmp_path / "config.yaml"
        config_path.write_text(self.YAML, encoding="utf-8")

        out, finding = self._run(config_path, False)

        assert "providers.ollama" in out and "providers.ollama-launch" in out
        assert finding.issues
        assert "ollama-launch" in config_path.read_text(encoding="utf-8")

    def test_doctor_fix_folds_and_writes_the_file(self, tmp_path):
        config_path = tmp_path / "config.yaml"
        config_path.write_text(self.YAML, encoding="utf-8")

        _out, finding = self._run(config_path, True)

        written = config_path.read_text(encoding="utf-8")
        assert "ollama-launch" not in written
        assert "Ollama (ILUM local)" in written
        assert finding.fixed == 1

    def test_doctor_leaves_a_different_key_alone(self, tmp_path):
        config_path = tmp_path / "config.yaml"
        config_path.write_text(self.YAML.replace(
            "  ollama-launch:\n    name: Ollama\n",
            "  ollama-launch:\n    name: Ollama\n    key_env: HERMES_CUSTOM_OLLAMA_LAUNCH_API_KEY\n",
        ), encoding="utf-8")

        out, finding = self._run(config_path, True)

        assert out.strip() == ""
        assert finding.fixed == 0
        assert "ollama-launch" in config_path.read_text(encoding="utf-8")


class TestMigration:
    def test_migration_folds_the_duplicate_and_keeps_the_ledger_shape(self, _isolate_hermes_home):
        from hermes_cli.config import load_config, save_config
        from hermes_cli.config_migrations import MIGRATIONS, run_migrations

        config = _duplicate_pair_model_config()
        cfg = load_config()
        cfg.update(config)
        save_config(cfg)

        steps = dict(MIGRATIONS)
        assert 56 in steps
        results = {"config_added": [], "warnings": []}
        steps[56](results, True)

        providers = load_config()["providers"]
        assert list(providers) == ["ollama"]
        assert "solara:candidate-20261127" in providers["ollama"]["models"]
        assert any("ollama-launch" in entry for entry in results["config_added"])

    def test_migration_56_is_the_latest_step(self):
        from hermes_cli.config import check_config_version
        from hermes_cli.config_migrations import MIGRATIONS

        assert MIGRATIONS[-1][0] == max(version for version, _fn in MIGRATIONS)
        _current, latest = check_config_version()
        assert MIGRATIONS[-1][0] <= latest

    def test_migration_keeps_a_list_shaped_catalogue_on_disk(self, _isolate_hermes_home):
        # The migration reads config.yaml raw, so a hand-written (or older) `models:` list reaches
        # the fold as-is. Writing back only the donor's mapping would silently drop the user's list.
        from hermes_cli.config import get_config_path, read_user_config_raw
        from hermes_cli.config_migrations import MIGRATIONS

        get_config_path().write_text(
            "model:\n  provider: ollama\n  default: architect:v8-5-9b\n"
            "providers:\n"
            "  ollama:\n    name: Ollama (ILUM local)\n    base_url: http://127.0.0.1:11434/v1\n"
            "    models:\n      - architect:v8-5-9b\n      - solara:curated-20261101\n"
            "  ollama-launch:\n    name: Ollama\n    base_url: http://127.0.0.1:11434/v1\n"
            "    models:\n      qwen3:8b: {}\n",
            encoding="utf-8",
        )

        steps = dict(MIGRATIONS)
        steps[56]({"config_added": [], "warnings": []}, True)

        providers = read_user_config_raw()["providers"]
        assert list(providers) == ["ollama"]
        assert set(providers["ollama"]["models"]) == {
            "architect:v8-5-9b", "solara:curated-20261101", "qwen3:8b"}


class TestCronJobStore:
    """The fold also moves a per-job provider pin in the profile's own cron store.

    ``cron.jobs`` inside ``config.yaml`` has no reader: ``cron.jobs.load_jobs()`` reads
    ``<home>/cron/jobs.json``, the store the Desktop cron editor writes from its model picker. A
    fold that rewrote only the config left that pin naming the deleted key, and every run of the
    job stopped with ``AuthError: Unknown provider 'ollama-launch'``.
    """

    PIN = {"provider": "ollama-launch", "model": "solara:candidate-20261127"}

    def _create_job(self, home, **pin):
        from cron.jobs import create_job, use_cron_store

        with use_cron_store(home):
            return create_job(prompt="say hi", schedule="0 9 * * *", name="pinned", **pin)

    def _stored_jobs(self, home):
        from cron.jobs import load_jobs, use_cron_store

        with use_cron_store(home):
            return load_jobs()

    def test_migration_moves_the_job_pin_and_leaves_the_scheduler_alone(self, _isolate_hermes_home):
        from hermes_constants import get_hermes_home
        from hermes_cli.config import load_config, save_config
        from hermes_cli.config_migrations import MIGRATIONS

        home = get_hermes_home()
        pinned = self._create_job(home, **self.PIN)
        other = self._create_job(home, provider="deepseek", model="deepseek-chat")
        cfg = load_config()
        cfg.update(_duplicate_pair_model_config())
        cfg["cron"] = {"provider": "chronos", "model_provider": "ollama-launch"}
        save_config(cfg)

        results = {"config_added": [], "warnings": []}
        dict(MIGRATIONS)[56](results, True)

        stored = {job["id"]: job for job in self._stored_jobs(home)}
        assert stored[pinned["id"]]["provider"] == "ollama"
        # Only the provider key moves: the pin's model is the user's choice and stays.
        assert stored[pinned["id"]]["model"] == self.PIN["model"]
        # A job pinned to an unrelated provider is untouched, field for field.
        assert stored[other["id"]] == other
        config = load_config()
        assert config["cron"]["model_provider"] == "ollama"
        # `cron.provider` names the SCHEDULER plugin, not an endpoint: never rewritten.
        assert config["cron"]["provider"] == "chronos"
        # The pin resolves now; the deleted key still fails loudly.
        import pytest

        from hermes_cli.runtime_provider import AuthError, resolve_runtime_provider

        with pytest.raises(AuthError):
            resolve_runtime_provider(requested=self.PIN["provider"])
        assert resolve_runtime_provider(requested=stored[pinned["id"]]["provider"])

    def test_migration_without_duplicates_leaves_the_job_store_byte_identical(self, _isolate_hermes_home):
        from hermes_constants import get_hermes_home
        from hermes_cli.config import load_config, save_config
        from hermes_cli.config_migrations import MIGRATIONS

        home = get_hermes_home()
        self._create_job(home, **self.PIN)
        jobs_file = home / "cron" / "jobs.json"
        before = jobs_file.read_bytes()
        cfg = load_config()
        cfg["model"] = {"provider": "ollama", "default": "architect:v8-5-9b"}
        cfg["providers"] = {"ollama": {"name": "Ollama", "base_url": OLLAMA_URL}}
        save_config(cfg)

        results = {"config_added": [], "warnings": []}
        dict(MIGRATIONS)[56](results, True)

        assert jobs_file.read_bytes() == before

    def test_doctor_fix_moves_the_job_pin(self, tmp_path):
        import contextlib
        import io

        from hermes_cli import doctor_config

        config_path = tmp_path / "config.yaml"
        config_path.write_text(TestDoctor.YAML, encoding="utf-8")
        pinned = self._create_job(tmp_path, **self.PIN)

        finding = doctor_config.Finding()
        with contextlib.redirect_stdout(io.StringIO()):
            doctor_config._drift_duplicate_endpoints(finding, True, config_path)

        [stored] = self._stored_jobs(tmp_path)
        assert stored["id"] == pinned["id"]
        assert stored["provider"] == "ollama"
        assert stored["model"] == self.PIN["model"]
        assert finding.fixed == 1
