from __future__ import annotations

import json
from pathlib import Path

import pytest

from conftest import SKILL, capability_page, run_script
from lib.locators import LocatorError, profile_for, resolve_locator
from lib.validation import validate_workspace


def _write(root: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


PACK_CASES = [
    (
        "python",
        {
            "backend/pyproject.toml": "[project]\nname='app'\n",
            "backend/app.py": "@app.post('/login')\ndef login():\n    return {'ok': True}\n",
        },
        "backend",
        "route",
        "POST /login",
        "python.md",
    ),
    (
        "javascript",
        {
            "frontend/package.json": json.dumps({"scripts": {"build": "vite build"}}),
            "frontend/routes.js": "router.get('/profile', handler)\n",
        },
        "frontend",
        "route",
        "GET /profile",
        "javascript.md",
    ),
    (
        "java",
        {
            "service/pom.xml": "<project></project>\n",
            "service/src/main/java/App.java": (
                "@RestController\npublic class App {\n"
                "    @GetMapping(\"/ping\")\n    public String ping() { return \"pong\"; }\n}\n"
            ),
        },
        "service",
        "route",
        "GET /ping",
        "java-kotlin.md",
    ),
    (
        "go",
        {
            "gateway/go.mod": "module example.com/gateway\n\ngo 1.22\n",
            "gateway/main.go": (
                "package main\nfunc main() {}\n"
                "func register(r Router) { r.GET(\"/health\", health) }\n"
            ),
        },
        "gateway",
        "route",
        "GET /health",
        "go.md",
    ),
    (
        "ruby",
        {
            "shop/Gemfile": "source 'https://rubygems.org'\n",
            "shop/config/routes.rb": "Rails.application.routes.draw do\n  get '/home', to: 'home#index'\nend\n",
        },
        "shop",
        "route",
        "GET /home",
        "ruby.md",
    ),
    (
        "php",
        {
            "api/composer.json": "{}\n",
            "api/routes/web.php": "Route::get('/orders', [OrderController::class, 'index']);\n",
        },
        "api",
        "route",
        "GET /orders",
        "php.md",
    ),
    (
        "dotnet",
        {
            "web/Web.csproj": "<Project Sdk=\"Microsoft.NET.Sdk.Web\"></Project>\n",
            "web/Program.cs": (
                "[HttpGet(\"/items\")]\n"
                "public class ItemsController { }\n"
                "static void Main(string[] args) { }\n"
            ),
        },
        "web",
        "route",
        "GET /items",
        "dotnet.md",
    ),
    (
        "rust",
        {
            "cli/Cargo.toml": "[package]\nname = \"cli\"\n",
            "cli/src/main.rs": "#[get(\"/users\")]\nasync fn users() {}\nfn main() {}\n",
        },
        "cli",
        "route",
        "GET /users",
        "rust.md",
    ),
    (
        "c",
        {
            "native/CMakeLists.txt": "add_executable(app main.c)\n",
            "native/src/main.c": "int main(void) { return 0; }\n",
        },
        "native",
        "entrypoint",
        "main",
        "c-cpp.md",
    ),
    (
        "swift",
        {
            "ios/Package.swift": "// swift-tools-version:5.9\n",
            "ios/Sources/App/main.swift": "@main\nstruct App {}\n",
            "ios/Sources/App/routes.swift": "app.get(\"hello\") { req in req }\n",
        },
        "ios",
        "route",
        "GET hello",
        "swift.md",
    ),
    (
        "elixir",
        {
            "chat/mix.exs": "defmodule Chat.MixProject do end\n",
            "chat/lib/chat_web/router.ex": (
                "defmodule ChatWeb.Router do\n  get \"/users\", UserController, :index\nend\n"
            ),
            "chat/priv/repo/migrations/20240101_create_users.exs": "defmodule CreateUsers do end\n",
        },
        "chat",
        "route",
        "GET /users",
        "elixir.md",
    ),
    (
        "dart",
        {
            "mobile/pubspec.yaml": "name: mobile\n",
            "mobile/lib/main.dart": "void main() {}\nvoid routes(Router router) { router.get('/health', h); }\n",
        },
        "mobile",
        "route",
        "GET /health",
        "dart-flutter.md",
    ),
    (
        "shell",
        {
            "ops/deploy.sh": "#!/bin/sh\ndeploy() {\n  echo deploy\n}\n",
        },
        "ops",
        "entrypoint",
        "deploy",
        "shell.md",
    ),
]


@pytest.mark.parametrize(
    "pack_id,files,module,kind,value,reference",
    PACK_CASES,
    ids=[case[0] for case in PACK_CASES],
)
def test_each_pack_detects_its_surface_and_reference(
    tmp_path: Path,
    pack_id: str,
    files: dict[str, str],
    module: str,
    kind: str,
    value: str,
    reference: str,
) -> None:
    root = tmp_path / "repo"
    _write(root, files)
    out = root / "docs" / "retrace"
    proc = run_script("inventory.py", str(root), "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    modules = {m["path"]: m for m in summary["modules"]}
    assert module in modules
    assert pack_id in modules[module]["packs"]
    assert reference in modules[module]["references"]
    assert (SKILL / "references" / "stacks" / reference).is_file()
    data = json.loads((out / "inventory.json").read_text(encoding="utf-8"))
    module_surfaces = [
        (s["kind"], str(s["value"]))
        for s in data["surfaces"]
        if s["path"].startswith(module + "/")
    ]
    assert any(k == kind and value in v for k, v in module_surfaces), module_surfaces


def test_framework_detection_for_react_and_angular(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _write(
        root,
        {
            "web/package.json": json.dumps(
                {"dependencies": {"react": "^18.0.0", "react-dom": "^18.0.0"}}
            ),
            "web/src/App.tsx": "export function App() {\n  return <Routes><Route path=\"/cart\" /></Routes>;\n}\n",
            "admin/package.json": json.dumps({"dependencies": {"@angular/core": "^18.0.0"}}),
            "admin/angular.json": "{\"projects\": {}}\n",
            "admin/src/app/app.routes.ts": "export const routes = [{ path: 'orders', component: Orders }];\n",
        },
    )
    proc = run_script("inventory.py", str(root))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    modules = {m["path"]: m for m in summary["modules"]}
    assert modules["web"]["frameworks"] == ["node", "react"]
    assert {"react.md", "node.md", "javascript.md", "generic.md"} <= set(
        modules["web"]["references"]
    )
    assert modules["admin"]["frameworks"] == ["angular", "node"]
    assert {"angular.md", "node.md", "javascript.md", "generic.md"} <= set(
        modules["admin"]["references"]
    )
    assert {"angular", "node", "react"} <= set(summary["frameworks"])


def test_ruby_and_elixir_end_keyword_profiles(tmp_path: Path) -> None:
    (tmp_path / "service.rb").write_text(
        "class Service\n"
        "  def login(user)\n"
        "    if user\n"
        "      validate(user)\n"
        "    end\n"
        "  end\n"
        "\n"
        "  def logout\n"
        "  end\n"
        "end\n",
        encoding="utf-8",
    )
    login = resolve_locator(tmp_path, ".", "service.rb", "symbol", "login")
    assert login["lines"] == [2, 6]
    klass = resolve_locator(tmp_path, ".", "service.rb", "symbol", "Service")
    assert klass["lines"] == [1, 10]

    (tmp_path / "chat.ex").write_text(
        "defmodule Chat do\n"
        "  def login(user) do\n"
        "    if user do\n"
        "      :ok\n"
        "    end\n"
        "  end\n"
        "end\n",
        encoding="utf-8",
    )
    elixir = resolve_locator(tmp_path, ".", "chat.ex", "symbol", "login")
    assert elixir["lines"] == [2, 6]


def test_shell_c_generic_and_local_profiles(tmp_path: Path) -> None:
    (tmp_path / "deploy.sh").write_text(
        "#!/bin/sh\ndeploy() {\n  echo hi\n}\n", encoding="utf-8"
    )
    shell = resolve_locator(tmp_path, ".", "deploy.sh", "symbol", "deploy")
    assert shell["lines"] == [2, 2]

    (tmp_path / "main.cpp").write_text(
        "int helper() { return 1; }\nint main() { return helper(); }\n", encoding="utf-8"
    )
    cpp = resolve_locator(tmp_path, ".", "main.cpp", "symbol", "main")
    assert cpp["lines"] == [2, 2]

    (tmp_path / "worker.foo").write_text("FUNC alpha\n  body\n", encoding="utf-8")
    generic = resolve_locator(tmp_path, ".", "worker.foo", "symbol", "alpha")
    assert generic["lines"] == [1, 1]

    local = tmp_path / ".retrace" / "profiles"
    local.mkdir(parents=True)
    (local / "custom.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "id": "custom-foo",
                "description": "local test profile",
                "extensions": [".foo"],
                "block": "line",
                "definition_patterns": ["^FUNC\\s+{token}\\b"],
            }
        ),
        encoding="utf-8",
    )
    resolve_locator(tmp_path, ".", "worker.foo", "symbol", "alpha")
    assert profile_for("worker.foo", tmp_path)["id"] == "custom-foo"

    other = tmp_path / "other"
    override = other / ".retrace" / "profiles"
    override.mkdir(parents=True)
    (other / "worker.bar").write_text("FUNC beta\n  body\n", encoding="utf-8")
    (override / "override.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "id": "generic",
                "description": "override generic",
                "extensions": ["*"],
                "block": "line",
                "definition_patterns": ["^FUNC\\s+{token}\\b"],
            }
        ),
        encoding="utf-8",
    )
    assert profile_for("worker.bar", other)["id"] == "generic"
    assert "FUNC" in profile_for("worker.bar", other)["definition_patterns"][0]
    assert resolve_locator(other, ".", "worker.bar", "symbol", "beta")["lines"] == [1, 1]

    (tmp_path / "dup.foo").write_text("alpha\nalpha\n", encoding="utf-8")
    with pytest.raises(LocatorError, match="ambiguous"):
        resolve_locator(tmp_path, ".", "dup.foo", "symbol", "alpha")


def test_polyglot_evidence_validates_across_modules(workspace_factory) -> None:
    files = {
        "backend/App.java": (
            "public class App {\n"
            "    @GetMapping(\"/ping\")\n"
            "    public String ping() {\n"
            "        return \"pong\";\n"
            "    }\n"
            "}\n"
        ),
        "frontend/src/App.tsx": "export function App() {\n  return <div>ok</div>;\n}\n",
        "scripts/deploy.sh": "#!/bin/sh\ndeploy() {\n  echo ok\n}\n",
        "worker/service.foo": "alpha\nbeta worker\ngamma\n",
    }
    evidence = (
        "| E-01 | R1, failure paths | backend | App.java | route | GET /ping |\n"
        "| E-02 | R1, failure paths | frontend | src/App.tsx | symbol | App |\n"
        "| E-03 | R1, failure paths | scripts | deploy.sh | symbol | deploy |\n"
        "| E-04 | R1, failure paths | worker | service.foo | symbol | beta |"
    )
    page = capability_page().replace(
        "| E-01 | R1, failure paths | backend | auth.py | symbol | login |",
        evidence,
    )
    root, workspace = workspace_factory(page, files=files)
    code, errors, warnings = validate_workspace(workspace, root)
    assert code == 0, errors
    assert warnings == []


def test_pack_profiles_and_references_are_complete() -> None:
    packs_dir = SKILL / "scripts" / "packs"
    stacks_dir = SKILL / "references" / "stacks"
    pack_files = sorted(packs_dir.glob("*.json"))
    referenced: set[str] = set()
    for path in pack_files:
        pack = json.loads(path.read_text(encoding="utf-8"))
        reference = pack.get("reference")
        assert reference, path
        assert (stacks_dir / reference).is_file(), reference
        referenced.add(str(reference))
        for rule in pack.get("frameworks", []) or []:
            fw_ref = rule.get("reference")
            assert fw_ref, (path, rule)
            assert (stacks_dir / fw_ref).is_file(), fw_ref
            referenced.add(str(fw_ref))
        for ext in (pack.get("when") or {}).get("extensions", []):
            if ext == "*":
                continue
            profile = profile_for("file" + str(ext))
            assert profile is not None and profile["id"] != "generic", (path, ext)
    existing = {p.name for p in stacks_dir.glob("*.md")} - {"README.md"}
    assert existing == referenced
    index = (stacks_dir / "README.md").read_text(encoding="utf-8")
    for name in existing:
        assert name in index
    locators_text = (SKILL / "scripts" / "lib" / "locators.py").read_text(encoding="utf-8")
    assert "PYTHON_EXTS" not in locators_text
    assert "BRACE_EXTS" not in locators_text
