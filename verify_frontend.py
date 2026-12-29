"""Offline cross-check for a local HGJ310V4 2.1.5 UI bundle. Never execute it."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
WRAPPER = re.compile(
    r'(\w+):function\([^)]*\)\{(?:var e=\{showLoading:!1,acceptUnAuth:!0\};)?'
    r'return (?:\w+\?)?Object\(G\["a"\]\)\("(get|post|put|delete)","/([^/?" ]+)')
CALL = re.compile(r'\bmt\.\w+\.\w+\.(\w+)\(([^()]*)\)')
FIELDS = frozenset("type postData interfaceId ssid activeData ruleId key id categoryId filterId "
                   "countryCode priorityType index options".split())


HTTP_SITE = re.compile(
    r'Object\(G\["a"\]\)\("(get|post|put|delete)",'
    r'("/[A-Za-z0-9_/?=]+"(?:\.concat\(\w+(?:,"/[A-Za-z0-9_/]*")?\))*)'
    r'(?:,(?:\w+|\{\}))*\)')
LOG_BRANCHES = {"log_clear": "clear", "log_save": "save"}


def verify_http_sites(source, reads):
    """Account for both log branches and compare fixed GET paths without emitting URLs."""
    sites = set()
    checked = set()
    for wrapper in WRAPPER.finditer(source):
        name = wrapper[1]
        start = source.index('Object(G["a"])(', wrapper.start(), wrapper.end())
        conditional = source[start - 1] == "?"
        if conditional != (name in LOG_BRANCHES):
            raise ValueError("HTTP呼び出しの分岐が一致しません。")
        for branch in range(2 if conditional else 1):
            call = HTTP_SITE.match(source, start)
            if not call or start in sites or call[1] != wrapper[2]:
                raise ValueError("HTTP呼び出しの形式が不明です。")
            sites.add(start)
            if conditional:
                path = "/service/log/" + LOG_BRANCHES[name]
                expected = f'"{path}"' if branch else f'"{path}?logName=".concat(e)'
                if call[1] != "post" or call[2] != expected:
                    raise ValueError("ログ操作の分岐が一致しません。")
            if name in reads:
                if name in checked or call[1] != "get" or call[2] != json.dumps(reads[name]["path"]):
                    raise ValueError("固定の読み取り先が一致しません。")
                checked.add(name)
            end = call.end()
            if not source.startswith(":" if conditional and branch == 0 else "}", end):
                raise ValueError("HTTP呼び出しの終端が不明です。")
            start = end + 1
    literal_sites = {m.start() for m in re.finditer(r'Object\([\w$]+\["a"\]\)\("(?:get|post|put|delete)","/', source)}
    if checked != reads.keys() or sites != literal_sites or len(sites) != source.count('Object(G["a"])('):
        raise ValueError("未照合の読み取り先またはHTTP呼び出しがあります。")
    return {"http_sites": len(sites), "verified_read_paths": len(checked)}


def experimental_read_routes():
    """Independent UI expectations for scoped routes, shared constants for fixed ones."""
    import admin_language
    import firmware_settings
    import gateway_usage
    import inventory
    import link_diagnostics
    import scoped_reads
    import screen_queries
    import supplemental_reads
    import wan_settings

    paths = {name: path for name, (_, path) in supplemental_reads.READS.items()}
    paths.update(gateway_usage.PATHS)
    paths.update({name: prefix + "{0}" for name, (prefix, _) in scoped_reads.READS.items()})
    paths.update({
        "user_list": "/gateway/users/{0}",
        "security_level_passoword_get": "/gateway/users/web/securityLevel?name={0}",
        "devices_getOne": inventory.CATALOG["devices_list"]["path"] + "/{0}",
        "language_get": admin_language.PATH + "/{0}",
        "wan_get_one": "/network/wan/{0}",
        "macclone_get": "/network/wan/{0}/macClone",
        "radio_get": "/wifi/{0}/radio",
        "ssid_list_all": "/wifi/{0}/ssid",
        "ssid_get": "/wifi/{0}/ssid/{1}",
        "ssid_accesscontrol_get": "/wifi/{0}/ssid/{1}/accessControl",
        "scan_result": "/wifi/{0}/scanResult",
    })
    if (paths["wan_get_one"].format(0) != link_diagnostics.WAN
            or paths["macclone_get"].format(0) != wan_settings.CLONE
            or any(paths["user_list"].format(key) != path for key, path in supplemental_reads.ACCOUNT_PATHS.items())):
        raise ValueError("照会対象の指定と経路が一致しません。")
    routes = {name: ("get", path) for name, path in paths.items()}
    routes.update({name: ("post", path) for name, path in {
        "user_check_default": "/gateway/users/web/checkDefault",
        "get_login_captcha": screen_queries.CAPTCHA_PATH,
        "upgrade_status": firmware_settings.STATUS_PATH,
        "diagnostics_routehops": link_diagnostics.HOPS,
        "generate_parental_report": "/security/parentalControl/generate",
    }.items()})
    expected = {row["name"]: row["method"].lower() for row in inventory.coverage()["operations"]
                if row["status"] == "experimental_read"}
    if {name: method for name, (method, _) in routes.items()} != expected:
        raise ValueError("実験的照会の一覧と検証対象が一致しません。")
    return routes


def verify_experimental_reads(source, routes):
    checked = set()
    for wrapper in WRAPPER.finditer(source):
        name = wrapper[1]
        if name not in routes:
            continue
        start = source.index('Object(G["a"])(', wrapper.start(), wrapper.end())
        call = HTTP_SITE.match(source, start)
        params = re.match(r'\w+:function\(([\w,]*)\)', wrapper[0])
        if not call or not params or name in checked:
            raise ValueError("実験的照会の定義を確認できません。")
        args = params[1].split(",")
        if len(set(args)) != len(args):
            raise ValueError("照会引数が重複しています。")
        path = call[2].split('"')[1]
        for arg, suffix in re.findall(r'\.concat\((\w+)(?:,"([^"]*)")?\)', call[2]):
            if arg not in args:
                raise ValueError("照会引数の参照元が不明です。")
            path += "{" + str(args.index(arg)) + "}" + suffix
        if (call[1], path) != routes[name]:
            raise ValueError("実験的照会のメソッド・経路・引数順が一致しません。")
        checked.add(name)
    if checked != routes.keys():
        raise ValueError("未照合の実験的照会があります。")
    return len(checked)


def inspect_bundle(source, catalog, pending):
    expected = Counter((section, method, name) for section, verbs in catalog.items()
                       for method, names in verbs.items() for name in names)
    actual = Counter((m[3], m[2].upper(), m[1]) for m in WRAPPER.finditer(source))
    if not expected or actual != expected:
        raise ValueError("API定義の分類・メソッド・名前・件数が対応表と一致しません。")
    # Pending names must be unique even across sections. The full catalog
    # includes two unrelated restore functions, distinguished by section.
    counts = Counter(name for _, _, name in expected.elements())
    names = [name for group in pending.values() for name in group]
    if len(set(names)) != len(names) or any(counts[name] != 1 for name in names):
        raise ValueError("未確認APIを一意に特定できません。")
    evidence = dict.fromkeys(names)
    for match in CALL.finditer(source):
        name = match[1]
        if name not in evidence:
            continue
        start = source.rfind('Object(R["a"])', max(0, match.start() - 400), match.start())
        prefix = source[start:match.start()]
        aliases = dict(re.findall(r'\b(\w+)=t\.(\w+)', prefix))
        args = [aliases.get(arg) for arg in match[2].split(",")]
        if (start < 0 or "function(e,t){" not in prefix or evidence[name] is not None
                or any(field not in FIELDS for field in args) or args[-1] != "options"):
            raise ValueError("呼び出し元の引数を確認できません。")
        evidence[name] = args[:-1]
    return evidence


# This build imports Vuex and the action constants separately. Short export
# keys are reused by unrelated modules, so never search for a key globally.
MODULE = re.compile(r'(?:^|[,{])"?[a-f0-9]{4}"?:function\(e,t,a\)\{')
IMPORT = re.compile(r'(?<![\w$])([\w$]+)=(?:\((?:a\("\w+"\),)+)?a\("(7921|2f62)"\)')
MAP = re.compile(r'Object\(([\w$]+)\["b"\]\)\(\{([^{}]*)\}\)')
BIND = re.compile(r'(?:^|,)([A-Z][A-Z0-9_]+):([\w$]+)\["(\w+)"\](?=,|$)')


DISPATCH = re.compile(r'\.dispatch\(([\w$]+)\["(\w+)"\](?=[,)])')


def inspect_state_dispatches(source, keys):
    """Identify Vuex actions whose body only commits UI state in the saved build."""
    modules = re.split(r'(?:^|[,{])"?7921"?:function\(e,t,a\)\{', source)
    if len(modules) != 2:
        raise ValueError("画面処理の定数を確認できません。")
    definitions = MODULE.split(modules[1], maxsplit=1)[0]
    exports = re.findall(r'a\.d\(t,"(\w+)",function\(\)\{return ([\w$]+)\}\)', definitions)
    values = re.findall(r'(?:var |,)([\w$]+)="(\w+)"', definitions)
    counts = Counter()
    for key, count in Counter(keys).items():
        symbols = [symbol for name, symbol in exports if name == key]
        names = [name for symbol, name in values if symbol in symbols]
        if len(symbols) != 1 or len(names) != 1:
            raise ValueError("画面処理の名前が一意ではありません。")
        prefix = 'Object(R["a"])(i,N["' + key + '"],function(e'
        # Match the complete action. Calls following a commit must not be ignored.
        body = (r'(?:\)\{var t=e\.commit;t\(M\["\w+"\],![01]\)'
                r'|,t\)\{var a=e\.commit;a\(M\["\w+"\],t\)'
                r'|,t\)\{var a=e\.commit;a\(M\["ob"\],!1\);var n=\{error:t,value:!0\};a\(M\["P"\],n\))\}\)')
        if source.count(prefix) != 1 or not re.search(re.escape(prefix) + body, source):
            raise ValueError("画面状態だけを更新する処理か確認できません。")
        counts[names[0]] += count
    return dict(counts)


def inspect_ui_calls(source, fields, *, catalog=None, direct=False, state_keys=None):
    """Count mapped methods or explicit Vuex dispatches, without executing the bundle."""
    keys = {}
    sections = {}
    if catalog is not None:
        for section, verbs in catalog.items():
            for names in verbs.values():
                for name in names:
                    sections.setdefault(name, []).append(section)
    modules = MODULE.split(source)
    for module in modules:
        if 'a("7921")' not in module:
            continue
        imports = {alias: key for alias, key in IMPORT.findall(module)}
        for call in CALL.finditer(module):
            name = call[1]
            if catalog is None:
                if name not in fields:
                    continue
            else:
                # The store namespace can differ from the HTTP section.
                # Only use it to disambiguate names shared across sections.
                groups = sections.get(name, [])
                group = groups[0] if len(groups) == 1 else call[0].split(".")[1]
                if groups.count(group) != 1:
                    raise ValueError("APIの分類を特定できません。")
                name = (group, name)
            start = module.rfind('Object(R["a"])', max(0, call.start() - 400), call.start())
            action = re.match(r'Object\(R\["a"\]\)\(\w+,(\w+)\["(\w+)"\],function\(e(?:,t)?\)', module[start:call.start()])
            if not action or imports.get(action[1]) != "7921" or action[2] in keys:
                raise ValueError("内部処理の識別子を一意に確認できません。")
            keys[action[2]] = name
    if catalog is None and set(keys.values()) != {name for name, args in fields.items() if args is not None}:
        raise ValueError("内部処理とAPI呼び出しの対応が一致しません。")

    evidence = {}
    for module in modules:
        if direct:
            imports = dict(IMPORT.findall(module))
            sites = DISPATCH.findall(module)
            if len(sites) != module.count(".dispatch(") or any(imports.get(alias) != "7921" for alias, _ in sites):
                raise ValueError("直接呼び出しの形式または内部処理の参照元を確認できません。")
            for _, key in sites:
                if key in keys:
                    name = keys[key]
                    evidence[name] = evidence.get(name, 0) + 1
                elif state_keys is not None:
                    state_keys.append(key)
            continue
        if 'a("7921")' not in module:
            continue
        imports = {alias: key for alias, key in IMPORT.findall(module)}
        mapped = {}
        for mapping in MAP.finditer(module):
            if imports.get(mapping[1]) != "2f62":
                continue
            for method, alias, key in BIND.findall(mapping[2]):
                if imports.get(alias) != "7921":
                    continue
                if method in mapped and mapped[method] != key:
                    raise ValueError("同じ画面メソッドに異なる内部処理が割り当てられています。")
                mapped[method] = key
        for method, key in mapped.items():
            if key in keys:
                name = keys[key]
                sites = len(re.findall(r'\.' + re.escape(method) + r'\(', module))
                evidence[name] = evidence.get(name, 0) + sites
    if direct and catalog is not None:
        groups = {}
        for (section, name), count in evidence.items():
            groups.setdefault(section, {})[name] = count
        return groups
    if catalog is not None:
        return {group: {name: evidence.get((group, name)) for names in verbs.values() for name in names}
                for group, verbs in catalog.items()}
    return evidence


# Only accept the literal URLs and simple concatenations in this firmware.
# Names below describe positions in the HTTP helper call, not wire contents.
HELPER = re.compile(
    r'Object\(G\["a"\]\)\("(post|put|delete)",'
    r'("/[A-Za-z0-9_/?=]+"(?:\.concat\(\w+(?:,"/[A-Za-z0-9_/]*")?\))*)'
    r',(\w+|\{\})(?:,(\w+))?\)')


def inspect_bindings(source, fields):
    """Follow positional arguments without recording URLs, data or JS text."""
    result = {}
    for wrapper in WRAPPER.finditer(source):
        name = wrapper[1]
        if name not in fields:
            continue
        if name in result:
            raise ValueError("API関数が重複しています。")
        fragment = source[wrapper.start():wrapper.start() + 600]
        header = re.match(r'\w+:function\(([\w,]+)\)\{return ', fragment)
        if not header:
            raise ValueError("引数宣言を確認できません。")
        params = header[1].split(",")
        if len(set(params)) != len(params):
            raise ValueError("引数宣言が重複しています。")
        args = fields[name]
        if args is not None and (len(params) not in (len(args), len(args) + 1)
                                 or any(arg not in FIELDS for arg in args)):
            raise ValueError("引数の対応が不明です。")
        labels = [None] * len(params) if args is None else [*args, "options"]
        bindings = dict(zip(params, labels))
        rest = fragment[header.end():]
        conditional = re.match(r'(\w+)\?', rest)
        if conditional:
            if name != "log_clear" or conditional[1] != params[0]:
                raise ValueError("未対応の分岐です。")
            rest = rest[conditional.end():]
        variants = []
        for branch in range(2 if conditional else 1):
            call = HELPER.match(rest)
            if not call or call[1] != wrapper[2] or not call[2].startswith('"/' + wrapper[3] + '/'):
                raise ValueError("HTTP呼び出しを照合できません。")
            url_args = re.findall(r'\.concat\((\w+)', call[2])
            used = url_args + [v for v in call.group(3, 4) if v and v != "{}"]
            if used != params[branch:]:
                raise ValueError("HTTP引数の順序が一致しません。")
            variants.append({"url_arguments": [bindings[v] for v in url_args],
                             "body_argument": "empty_object" if call[3] == "{}" else bindings[call[3]]})
            rest = rest[call.end():]
            if not rest.startswith(":" if conditional and not branch else "}"):
                raise ValueError("HTTP呼び出しの終端が不明です。")
            rest = rest[1:]
        result[name] = variants
    if result.keys() != fields.keys():
        raise ValueError("未確認APIの送信引数を照合できません。")
    return result


def verify_account_forms(source, forms):
    """Check only the known 2.1.5 form builders. Never return source text or values."""
    endings = {
        "user_validate": r'return a=\{([^{}]+)\},a',
        "change_password": r',h=\{([^{}]+)\};return a\|\|\(h\.(\w+)=r\),h',
    }
    error = "管理者フォームの項目または呼び出しが一致しません。"
    if set(forms) != set(endings):
        raise ValueError(error)
    for name, ending in endings.items():
        builders = re.findall(r'\b' + name + r':function\(e\)\{([^{}]*(?:\{\}[^{}]*)?' + ending + r')\}', source)
        if len(builders) != 1:
            raise ValueError(error)
        body, literal, *conditional = builders[0]
        if conditional and 'a=e.userName===e.originUserName,r=e.userName;a||(r=e.originUserName);' not in body:
            raise ValueError(error)
        fields = []
        for pair in literal.split(","):
            match = re.fullmatch(r'(\w+):(?:\w+|e\.userName|n\["sb"\]\.WEB)', pair)
            if not match:
                raise ValueError(error)
            fields.append(match[1])
        method = "USER_VALIDATE" if name == "user_validate" else "USER_CHANGE_PASSWORD"
        call = (r'\bvar (?:e=this,)?t=\w+\["a"\]\.gateway_account_ex\.' + name +
                r'\(\{[^{}]+\}\)(?:,a="change_pass_success_confirm")?;\w+\.' +
                method + r'\(\{type:t\.type,postData:t,options:\{')
        if (len(re.findall(call, source)) != 1
                or forms[name] != {"fields": fields, "when_username_changes": conditional}):
            raise ValueError(error)


def inspect_menus(source, *, navigation=None):
    """Read literal menu and leaf declarations. Never infer runtime access from a route."""
    screens = {}
    for menu, namespace in (("A", "fe"), ("B", "pe")):
        alias_pattern = (r'\b(\w+)=' + namespace + r'\["(qb|ub)"\]\.(\w+)\b')
        aliases = {}
        for alias, group, value in re.findall(alias_pattern, source):
            if alias in aliases:
                raise ValueError("メニューの識別子が重複しています。")
            aliases[alias] = (group, value)
        def parse_conditions(body):
            conditions = {}
            for field, group, allowed in (
                ("activeMode", "qb", {"ROUTER", "BRIDGE"}),
                ("roles", "ub", {"ADMIN", "ROOT", "TECHNICIAN", "DEVELOPER"}),
            ):
                found = re.findall(r'(?:^|,)' + field + r':\[([^\]]*)\]', body)
                if len(found) != 1:
                    raise ValueError("画面の表示条件を特定できません。")
                values = []
                for alias in found[0].split(",") if found[0] else []:
                    kind, value = aliases.get(alias, (None, None))
                    if kind != group or value not in allowed or value in values:
                        raise ValueError("画面の表示条件が未対応です。")
                    values.append(value)
                conditions["modes" if field == "activeMode" else "roles"] = values
            if "wanType:" in body:
                wan = re.findall(r'(?:^|,)wanType:' + namespace + r'\["xb"\]\.(IPV4|IPV6)(?=,|$)', body)
                if len(wan) != 1 or body.count("wanType:") != 1:
                    raise ValueError("WANの表示条件を特定できません。")
                conditions["wan_type"] = wan[0]
            return conditions

        prefix = r'\{path:' + namespace + r'\["b"\]\.(\w+)\.url,'
        leaf = re.compile(prefix + r'([^{}]+)\}')
        # The two saved route tables use one flat array of leaves per parent.
        parent = prefix + r'((?:[^{}]|\{name:"\w+"\})+?),children:\['
        parents = {}
        redirects = {}
        for match in re.finditer(parent, source):
            if "show:!0" not in match[2]:
                raise ValueError("親メニューの表示条件が不明です。")
            group = dict(name=match[1], **parse_conditions(match[2]))
            if navigation is not None:
                target = re.findall(r'redirect:\{name:"(\w+)"\}', match[2])
                if len(target) != 1 or match[1] in redirects:
                    raise ValueError("親メニューの遷移先が不明です。")
                redirects[match[1]] = {"target_name": target[0], "child_screen": None}
            pos = match.end()
            while True:
                child = leaf.match(source, pos)
                if not child or child[1] in parents:
                    raise ValueError("親メニューの子画面が不明または重複しています。")
                if navigation is not None:
                    names = re.findall(r'(?:^|,)name:"(\w+)"', child[2])
                    route = redirects[match[1]]
                    if len(names) != 1 or "show:!0" not in child[2]:
                        raise ValueError("子画面の名前が不明です。")
                    if names[0] == route["target_name"]:
                        if route["child_screen"] is not None:
                            raise ValueError("遷移先の子画面が重複しています。")
                        route["child_screen"] = child[1]
                parents[child[1]] = group
                pos = child.end()
                if source.startswith("]}", pos):
                    break
                if not source.startswith(",", pos):
                    raise ValueError("子画面一覧の区切りが不明です。")
                pos += 1

        for name, body in leaf.findall(source):
            if "component:" not in body or "show:!0" not in body:
                continue
            conditions = parse_conditions(body)
            if name in parents:
                conditions["parent"] = parents[name]
            page = screens.setdefault(name, {})
            if menu in page:
                raise ValueError("画面定義が重複しています。")
            page[menu] = conditions
        if navigation is not None:
            visible = [key for key, entries in screens.items() if menu in entries]
            paths = re.findall(prefix, source)
            expected = visible + list(redirects) + ["LOGIN", "NOT_FOUND"]
            if Counter(paths) != Counter(expected):
                raise ValueError("画面経路に未分類または重複があります。")
            leaves = dict(leaf.findall(source))
            login = leaves.get("LOGIN", "")
            fallback = ('{path:' + namespace + '["b"].NOT_FOUND.url,name:"notfound",'
                        'redirect:{name:"vhome"},show:!1}')
            if (not login.startswith('name:"login",') or "component:" not in login
                    or not login.endswith(",activeMode:[],roles:[],show:!1")
                    or fallback not in source or not leaves.get("HOMEPAGE", "").startswith('name:"vhome",')):
                raise ValueError("ログイン画面または未定義経路の処理が一致しません。")
            navigation[menu] = {"route_count": len(paths), "menu_screens": len(visible),
                                "outside_menu": {"LOGIN": "login", "NOT_FOUND": "HOMEPAGE"},
                                "parent_redirects": redirects}
    if not screens:
        raise ValueError("画面定義がありません。")
    return screens


def verify_menus(source, catalog, expected_navigation=None):
    navigation = {} if expected_navigation is not None else None
    screens = inspect_menus(source, navigation=navigation)
    if navigation != expected_navigation:
        raise ValueError("メニューの遷移先が一致しません。")
    if screens != {name: page.get("menu_conditions") for name, page in catalog.items()}:
        raise ValueError("画面の表示条件が一致しません。")
    for name, definitions in screens.items():
        menus = [menu for menu, entry in definitions.items() if "ADMIN" in entry["roles"]]
        if menus != catalog[name].get("menus"):
            raise ValueError("管理者向けのメニュー一覧が一致しません。")
    return len(screens)


def main():
    parser = argparse.ArgumentParser(description="保存済みの管理画面JSと対応表をオフライン照合")
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--emit", action="store_true", help="確認用に引数名だけをJSONで出力")
    args = parser.parse_args()

    def load(name):
        return json.loads((ROOT / name).read_text(encoding="utf-8"))

    try:
        catalog = load("frontend_catalog.json")
        source = args.bundle.read_text(encoding="utf-8")
        fields = inspect_bundle(source, catalog, load("unverified.json"))
        http = verify_http_sites(source, load("read_catalog.json"))
        http["experimental_read_paths"] = verify_experimental_reads(source, experimental_read_routes())
        # Keep checking the four shared-profile call sites after partial implementation.
        shared = "ssid_bandsteering_update"
        calls = inspect_ui_calls(source, {**fields, shared: ["postData"]})
        if calls.pop(shared, None) != 4:
            raise ValueError("バンドステアリングの画面呼び出しが一致しません。")
        if args.emit:
            print(json.dumps(fields, ensure_ascii=False, indent=2))
            return
        verify_account_forms(source, load("frontend_forms.json"))
        navigation = load("frontend_navigation.json")
        screen_count = verify_menus(source, load("screen_catalog.json"), navigation)
        http["ui_routes"] = sum(row["route_count"] for row in navigation.values())
        if inspect_bindings(source, fields) != load("frontend_bindings.json"):
            raise ValueError("HTTP引数の記録が一致しません。")
        all_calls = inspect_ui_calls(source, {}, catalog=catalog)
        state_keys = []
        direct = inspect_ui_calls(source, {}, catalog=catalog, direct=True, state_keys=state_keys)
        dispatch = {"total_sites": source.count(".dispatch("), "api_sites": direct,
                    "state_commit_sites": inspect_state_dispatches(source, state_keys)}
        if dispatch != load("frontend_dispatch.json"):
            raise ValueError("Vuex直接呼び出しの記録が一致しません。")
        counts = [n for section in all_calls.values() for n in section.values()]
        if all_calls != load("frontend_ui_calls.json"):
            raise ValueError("画面メソッドの呼び出し記録が一致しません。")
        if fields != load("frontend_arguments.json"):
            raise ValueError("引数の記録が一致しません。")
    except (OSError, ValueError):
        parser.error("管理画面JSとメニュー・API定義または引数の記録を照合できません。版とファイルを確認してください。")
    print(json.dumps({**http, "screens": screen_count, "definitions": sum(len(v) for group in catalog.values() for v in group.values()),
                      "dispatch_sites": dispatch["total_sites"],
                      "dispatch_state_sites": len(state_keys),
                      "dispatch_api_sites": sum(sum(group.values()) for group in direct.values()),
                      "with_ui_call": sum(bool(n) for n in counts),
                      "mapped_without_ui_call": counts.count(0),
                      "without_ui_mapping": counts.count(None),
                      "pending_with_ui_call": sum(count > 0 for count in calls.values()),
                      "pending_mapped_without_ui_call": sum(count == 0 for count in calls.values()),
                      "pending_with_call": sum(v is not None for v in fields.values()),
                      "pending_without_call": sum(v is None for v in fields.values())}))


if __name__ == "__main__":
    main()
