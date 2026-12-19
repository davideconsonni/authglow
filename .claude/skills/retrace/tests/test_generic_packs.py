from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import SKILL, capability_page, run_script
from lib.locators import LocatorError, resolve_locator
from lib.validation import validate_workspace


def make_polyglot_repo(root: Path) -> None:
    (root / "backend" / "src" / "main" / "java" / "com" / "acme").mkdir(parents=True)
    (root / "backend" / "pom.xml").write_text(
        "<project><modules><module>service</module></modules></project>\n", encoding="utf-8"
    )
    (root / "backend" / "src" / "main" / "java" / "com" / "acme" / "OrderController.java").write_text(
        "@RestController\n"
        "@RequestMapping(\"/api/orders\")\n"
        "public class OrderController {\n"
        "    @GetMapping(\"/{id}\")\n"
        "    public Order get(@PathVariable Long id) {\n"
        "        return service.find(id);\n"
        "    }\n"
        "    @PostMapping(value = \"/checkout\")\n"
        "    public Order checkout() {\n"
        "        return service.checkout();\n"
        "    }\n"
        "    @Scheduled(cron = \"0 0 * * * *\")\n"
        "    public void expireCarts() {\n"
        "        service.expire();\n"
        "    }\n"
        "    public static void main(String[] args) {\n"
        "        run();\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    (root / "frontend" / "src" / "app").mkdir(parents=True)
    (root / "frontend" / "package.json").write_text(
        json.dumps({"scripts": {"build": "ng build", "start": "ng serve"}}), encoding="utf-8"
    )
    (root / "frontend" / "angular.json").write_text("{\"projects\": {}}\n", encoding="utf-8")
    (root / "frontend" / "src" / "app" / "app.routes.ts").write_text(
        "export const routes: Routes = [\n"
        "  { path: 'orders', component: OrdersComponent },\n"
        "  { path: 'checkout', loadComponent: () => import('./checkout') },\n"
        "];\n",
        encoding="utf-8",
    )
    (root / "frontend" / "src" / "App.tsx").write_text(
        "export function App() {\n"
        "  return <Routes><Route path=\"/cart\" element={<Cart />} /></Routes>;\n"
        "}\n",
        encoding="utf-8",
    )


def test_polyglot_java_angular_react_monorepo_detected_by_module(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    make_polyglot_repo(root)
    out = root / "docs" / "retrace"
    proc = run_script("inventory.py", str(root), "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    modules = {m["path"]: m for m in summary["modules"]}
    assert "backend" in modules and "frontend" in modules
    assert "java" in modules["backend"]["packs"]
    assert "javascript" in modules["frontend"]["packs"]
    assert "java" not in modules["frontend"]["packs"]
    data = json.loads((out / "inventory.json").read_text(encoding="utf-8"))
    values_by_module: dict[str, set[str]] = {}
    for surface in data["surfaces"]:
        values_by_module.setdefault(surface["module"], set()).add(surface["value"])
    backend = values_by_module.get("backend", set())
    frontend = values_by_module.get("frontend", set())
    assert "GET /{id}" in backend or "GET /api/orders" in backend or "GET /" in backend
    assert "POST /checkout" in backend
    assert "orders" in frontend and "checkout" in frontend and "/cart" in frontend
    assert data["counts"].get("job", 0) >= 1
    assert data["counts"].get("entrypoint", 0) >= 1


def test_unknown_language_uses_lines_evidence_and_validator_is_green(workspace_factory) -> None:
    page = capability_page().replace(
        "| E-01 | R1, failure paths | backend | auth.py | symbol | login |",
        "| E-01 | R1, failure paths | . | src/worker.foo | lines | 2-3 |",
    )
    root, workspace = workspace_factory(
        page, files={"src/worker.foo": "alpha\nbeta worker\ngamma\n"}
    )
    code, errors, warnings = validate_workspace(workspace, root)
    assert code == 0, errors
    assert warnings == []

    out = root / "other-out"
    proc = run_script("inventory.py", str(root), "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["scale"]["total_files"] >= 1
    assert any(m["path"] in ("src", ".") for m in summary["modules"])


def test_local_declarative_pack_adds_surface_without_core_change(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "worker.xyz").write_text("trigger('nightly')\n", encoding="utf-8")
    packs = root / ".retrace" / "packs"
    packs.mkdir(parents=True)
    (packs / "custom.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "id": "custom-x",
                "when": {"extensions": [".xyz"], "manifests": []},
                "surfaces": [
                    {
                        "kind": "job",
                        "extensions": [".xyz"],
                        "match": "trigger\\(",
                        "extract": [{"regex": "trigger\\('([^']+)'\\)", "template": "{0}"}],
                    }
                ],
                "file_surfaces": [],
            }
        ),
        encoding="utf-8",
    )
    out = root / "docs" / "retrace"
    proc = run_script("inventory.py", str(root), "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    data = json.loads((out / "inventory.json").read_text(encoding="utf-8"))
    assert "custom-x" in data["summary"]["tools"]["packs"]
    assert any(s["kind"] == "job" and s["value"] == "nightly" for s in data["surfaces"])


def test_java_symbol_profile_and_unknown_profile_fallback(tmp_path: Path) -> None:
    (tmp_path / "Controller.java").write_text(
        "@RestController\n"
        "public class Controller {\n"
        "    @GetMapping(\"/ping\")\n"
        "    public String ping() {\n"
        "        return \"pong\";\n"
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    block = resolve_locator(tmp_path, ".", "Controller.java", "symbol", "Controller")
    assert block["lines"] == [1, 7]
    route = resolve_locator(tmp_path, ".", "Controller.java", "route", "GET /ping")
    assert route["lines"] == [3, 6]

    (tmp_path / "worker.foo").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    unique = resolve_locator(tmp_path, ".", "worker.foo", "symbol", "beta")
    assert unique["lines"] == [2, 2]
    (tmp_path / "dup.foo").write_text("alpha\nbeta\nbeta\n", encoding="utf-8")
    with pytest.raises(LocatorError, match="ambiguous"):
        resolve_locator(tmp_path, ".", "dup.foo", "symbol", "beta")
    explicit = resolve_locator(tmp_path, ".", "worker.foo", "symbol", "beta", [2, 2])
    assert explicit["lines"] == [2, 2]
    lines = resolve_locator(tmp_path, ".", "worker.foo", "lines", "2-3")
    assert lines["lines"] == [2, 3]


def test_inventory_core_has_no_framework_detection_patterns() -> None:
    text = (SKILL / "scripts" / "inventory.py").read_text(encoding="utf-8")
    for forbidden in ("FastAPI", "GetMapping", "HandleFunc", "@router", "cron.schedule", "@app.post"):
        assert forbidden not in text
    pack_files = sorted((SKILL / "scripts" / "packs").glob("*.json"))
    ids = {json.loads(p.read_text(encoding="utf-8"))["id"] for p in pack_files}
    assert {"generic", "python", "javascript", "java", "go", "ruby", "php", "dotnet", "rust"} <= ids
