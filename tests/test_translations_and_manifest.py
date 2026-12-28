"""Validation tests for manifest, translations parity, and modern HA patterns."""

from __future__ import annotations

import ast
import json
from string import Formatter
import unittest

from tests._loader import COMPONENT_DIR, ROOT_DIR, ensure_component_package

ensure_component_package()

from custom_components.kostal_piko.const import STATUS_OPTIONS  # noqa: E402


def _flatten_leaves(obj: dict[str, object], prefix: str = "") -> dict[str, object]:
    leaves: dict[str, object] = {}
    for key, value in obj.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            leaves.update(_flatten_leaves(value, full))
        else:
            leaves[full] = value
    return leaves


def _extract_placeholders(text: str) -> set[str]:
    return {
        field_name
        for _, field_name, _, _ in Formatter().parse(text)
        if field_name is not None
    }


def _eval_fstring(node: ast.AST, env: dict[str, object]) -> str | None:
    """Evaluate a simple string literal or f-string using local bindings."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif (
                isinstance(value, ast.FormattedValue)
                and isinstance(value.value, ast.Name)
                and value.value.id in env
            ):
                parts.append(str(env[value.value.id]))
            else:
                return None
        return "".join(parts)
    return None


def _extract_translation_keys(source: str) -> set[str]:
    """Extract all entity translation_key values from a platform module via AST."""
    tree = ast.parse(source)

    # Map helper builders like _build_string_descriptions(index) -> (arg_name, node)
    helpers: dict[str, ast.FunctionDef] = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.args.args
    }

    def _keys_from_helper(func: ast.FunctionDef, arg_value: object) -> set[str]:
        arg_name = func.args.args[0].arg
        env: dict[str, object] = {arg_name: arg_value}
        keys: set[str] = set()
        for stmt in func.body:
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
            ):
                evaluated = _eval_fstring(stmt.value, env)
                if evaluated is not None:
                    env[stmt.targets[0].id] = evaluated
        for sub in ast.walk(func):
            if isinstance(sub, ast.Call):
                for kw in sub.keywords:
                    if kw.arg == "translation_key":
                        evaluated = _eval_fstring(kw.value, env)
                        if evaluated is not None:
                            keys.add(evaluated)
        return keys

    keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "translation_key":
                    if isinstance(kw.value, ast.Constant) and isinstance(
                        kw.value.value, str
                    ):
                        keys.add(kw.value.value)
        elif isinstance(node, ast.GeneratorExp):
            # Expand patterns like *(desc for idx in (1, 2, 3) for desc in _build_*(idx))
            iter_values: dict[str, list[object]] = {}
            for gen in node.generators:
                if (
                    isinstance(gen.target, ast.Name)
                    and isinstance(gen.iter, ast.Tuple | ast.List)
                    and all(isinstance(elt, ast.Constant) for elt in gen.iter.elts)
                ):
                    iter_values[gen.target.id] = [
                        elt.value
                        for elt in gen.iter.elts
                        if isinstance(elt, ast.Constant)
                    ]
                elif (
                    isinstance(gen.iter, ast.Call)
                    and isinstance(gen.iter.func, ast.Name)
                    and gen.iter.func.id in helpers
                    and len(gen.iter.args) == 1
                    and isinstance(gen.iter.args[0], ast.Name)
                    and gen.iter.args[0].id in iter_values
                ):
                    helper = helpers[gen.iter.func.id]
                    for val in iter_values[gen.iter.args[0].id]:
                        keys.update(_keys_from_helper(helper, val))
    return keys


class TestManifestAndTranslations(unittest.TestCase):
    """Ensure manifest, HACS metadata, translations, and AST checks are valid."""

    def test_manifest_requirements_iot_class_and_hassfest_key_order(self) -> None:
        manifest = json.loads(
            (COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8")
        )
        keys = list(manifest.keys())
        self.assertGreaterEqual(len(keys), 2)
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(
            keys[2:],
            sorted(keys[2:]),
            "manifest.json keys after domain and name must be strictly alphabetical (hassfest)",
        )
        self.assertEqual(manifest["domain"], "kostal_piko")
        self.assertEqual(manifest["iot_class"], "local_polling")
        self.assertEqual(manifest["integration_type"], "device")
        self.assertEqual(manifest["requirements"], [])
        self.assertTrue(manifest["config_flow"])
        self.assertEqual(manifest["version"], "1.1.0")
        self.assertEqual(
            manifest["dhcp"],
            [{"macaddress": "240BB1*"}, {"macaddress": "F07F0C*"}],
        )

        hacs = json.loads((ROOT_DIR / "hacs.json").read_text(encoding="utf-8"))
        self.assertEqual(hacs["name"], "Kostal PIKO")
        self.assertEqual(hacs["homeassistant"], "2025.8.0")
        self.assertTrue(hacs["render_readme"])

        readme = (ROOT_DIR / "README.md").read_text(encoding="utf-8")
        self.assertIn("2025.8.0", readme)

    def test_translations_parity_and_entity_coverage(self) -> None:
        strings = json.loads(
            (COMPONENT_DIR / "strings.json").read_text(encoding="utf-8")
        )
        en = json.loads(
            (COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8")
        )
        da = json.loads(
            (COMPONENT_DIR / "translations" / "da.json").read_text(encoding="utf-8")
        )

        # strings.json and translations/en.json must have exact value parity
        self.assertEqual(strings, en)

        en_leaves = _flatten_leaves(en)
        da_leaves = _flatten_leaves(da)
        self.assertEqual(set(en_leaves), set(da_leaves))

        # Every string leaf must have matching {placeholder} sets between en.json and da.json
        placeholder_keys_seen: set[str] = set()
        for leaf_key, en_val in en_leaves.items():
            da_val = da_leaves[leaf_key]
            self.assertIsInstance(en_val, str)
            self.assertIsInstance(da_val, str)
            assert isinstance(en_val, str) and isinstance(da_val, str)
            en_placeholders = _extract_placeholders(en_val)
            da_placeholders = _extract_placeholders(da_val)
            self.assertEqual(
                en_placeholders,
                da_placeholders,
                f"Placeholder mismatch for translation key {leaf_key!r}",
            )
            if en_placeholders:
                placeholder_keys_seen.add(leaf_key)
        self.assertIn("config.flow_title", placeholder_keys_seen)
        self.assertIn("config.step.dhcp_confirm.description", placeholder_keys_seen)
        self.assertIn("config.step.reauth_confirm.description", placeholder_keys_seen)

        # Every status enum option must be translated
        for status_key in STATUS_OPTIONS:
            self.assertIn(status_key, strings["entity"]["sensor"]["status"]["state"])
            self.assertIn(status_key, en["entity"]["sensor"]["status"]["state"])
            self.assertIn(status_key, da["entity"]["sensor"]["status"]["state"])

        # Every translation_key in sensor.py and binary_sensor.py must match strings.json
        sensor_src = (COMPONENT_DIR / "sensor.py").read_text(encoding="utf-8")
        sensor_keys = _extract_translation_keys(sensor_src)
        self.assertEqual(len(sensor_keys), 38)
        self.assertEqual(sensor_keys, set(strings["entity"]["sensor"].keys()))

        binary_src = (COMPONENT_DIR / "binary_sensor.py").read_text(encoding="utf-8")
        binary_keys = _extract_translation_keys(binary_src)
        self.assertEqual(binary_keys, set(strings["entity"]["binary_sensor"].keys()))

    def test_icons_json_valid_hassfest_rules_and_no_hardcoded_icons(self) -> None:
        icons = json.loads((COMPONENT_DIR / "icons.json").read_text(encoding="utf-8"))
        self.assertIn("entity", icons)

        sensor_src = (COMPONENT_DIR / "sensor.py").read_text(encoding="utf-8")
        binary_src = (COMPONENT_DIR / "binary_sensor.py").read_text(encoding="utf-8")
        sensor_keys = _extract_translation_keys(sensor_src)
        binary_keys = _extract_translation_keys(binary_src)

        # Icons should live in icons.json rather than hardcoded icon="mdi:..." in platforms
        self.assertNotIn('icon="mdi:', sensor_src)
        self.assertNotIn('icon="mdi:', binary_src)

        entity_icons = icons["entity"]
        self.assertEqual(set(entity_icons.keys()), {"sensor", "binary_sensor"})

        for platform, valid_keys in (
            ("sensor", sensor_keys),
            ("binary_sensor", binary_keys),
        ):
            platform_icons = entity_icons[platform]
            self.assertTrue(
                set(platform_icons.keys()).issubset(valid_keys),
                f"Unknown {platform} icon keys: {set(platform_icons.keys()) - valid_keys}",
            )
            for key, entry in platform_icons.items():
                default_icon = entry.get("default")
                self.assertIsInstance(default_icon, str)
                assert isinstance(default_icon, str)
                self.assertTrue(
                    default_icon.startswith("mdi:"),
                    f"Invalid default icon for {platform}.{key}: {default_icon!r}",
                )
                for state_name, state_icon in entry.get("state", {}).items():
                    self.assertIsInstance(state_icon, str)
                    self.assertTrue(
                        state_icon.startswith("mdi:"),
                        f"Invalid state icon for {platform}.{key}.{state_name}",
                    )
                    # Hassfest forbids state icons identical to the default icon
                    self.assertNotEqual(
                        state_icon,
                        default_icon,
                        f"{platform}.{key}.state.{state_name} must differ from default",
                    )

        # Every status enum state must have a dedicated icon
        status_state_icons = entity_icons["sensor"]["status"]["state"]
        self.assertEqual(set(status_state_icons.keys()), set(STATUS_OPTIONS))
        self.assertIn("on", entity_icons["binary_sensor"]["producing"]["state"])

    def test_modern_ha_and_http_patterns(self) -> None:
        config_flow_src = (COMPONENT_DIR / "config_flow.py").read_text(encoding="utf-8")
        self.assertNotIn("TextSelectorType.URL", config_flow_src)
        self.assertIn("OptionsFlowWithReload", config_flow_src)

        init_src = (COMPONENT_DIR / "__init__.py").read_text(encoding="utf-8")
        self.assertNotIn("add_update_listener", init_src)

        const_src = (COMPONENT_DIR / "const.py").read_text(encoding="utf-8")
        const_tree = ast.parse(const_src, filename="const.py")
        const_names = {
            target.id
            for node in const_tree.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        } | {
            node.target.id
            for node in const_tree.body
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
        }
        self.assertNotIn("PLATFORMS", const_names)

        api_src = (COMPONENT_DIR / "api.py").read_text(encoding="utf-8")
        self.assertIn('"Connection": "close"', api_src)
        self.assertNotIn("BasicAuth(", api_src)

        for platform_file in ("sensor.py", "binary_sensor.py"):
            src = (COMPONENT_DIR / platform_file).read_text(encoding="utf-8")
            self.assertIn("PARALLEL_UPDATES = 0", src)

        brand_dir = COMPONENT_DIR / "brand"
        for filename in (
            "icon.png",
            "icon@2x.png",
            "logo.png",
            "logo@2x.png",
        ):
            self.assertTrue((brand_dir / filename).is_file(), f"Missing brand/{filename}")

    def test_no_deprecated_ha_apis_or_optionsflow_antipatterns(self) -> None:
        forbidden_tokens = [
            "hass.add_job",
            "CONN_CLASS_LOCAL_POLL",
            "async_forward_entry_setup(",
            "def state(",
            "def unit_of_measurement(",
            "self.config_entry =",
        ]
        for py_file in sorted(COMPONENT_DIR.glob("*.py")):
            source = py_file.read_text(encoding="utf-8")
            ast.parse(source, filename=str(py_file))
            for token in forbidden_tokens:
                self.assertNotIn(
                    token,
                    source,
                    f"Forbidden deprecated pattern '{token}' found in {py_file.name}",
                )

    def test_diagnostics_to_redact_includes_sensitive_fields(self) -> None:
        diag_src = (COMPONENT_DIR / "diagnostics.py").read_text(encoding="utf-8")
        diag_tree = ast.parse(diag_src, filename="diagnostics.py")

        redact_value: ast.AST | None = None
        for node in diag_tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "TO_REDACT"
                for target in node.targets
            ):
                redact_value = node.value
                break
            if (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "TO_REDACT"
            ):
                redact_value = node.value
                break

        self.assertIsNotNone(redact_value, "TO_REDACT definition not found in diagnostics.py")
        assert redact_value is not None
        if (
            isinstance(redact_value, ast.Call)
            and isinstance(redact_value.func, ast.Name)
            and redact_value.func.id in {"set", "frozenset"}
            and len(redact_value.args) == 1
        ):
            redact_value = redact_value.args[0]

        self.assertIsInstance(redact_value, ast.Set | ast.List | ast.Tuple)
        assert isinstance(redact_value, ast.Set | ast.List | ast.Tuple)
        redact_tokens: set[str] = set()
        for elt in redact_value.elts:
            if isinstance(elt, ast.Name):
                redact_tokens.add(elt.id)
            elif isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                redact_tokens.add(elt.value)

        expected = {
            "CONF_HOST",
            "CONF_PASSWORD",
            "CONF_USERNAME",
            "inverter_name",
            "name",
            "serial_number",
            "title",
        }
        self.assertTrue(
            expected.issubset(redact_tokens),
            f"Missing required TO_REDACT entries in diagnostics.py: {expected - redact_tokens}",
        )
