import unittest

from inventory import coverage, FRONTEND_ARGUMENTS
from verify_frontend import inspect_bundle

CATALOG = {"wifi": {"POST": ["restore", "edit"]}, "gateway": {"POST": ["restore"]}}
PENDING = {"wifi": {"edit": "未確認"}}
SOURCE = ('restore:function(e){return Object(G["a"])("post","/wifi/restore",{},e)},'
          'restore:function(e,t){return Object(G["a"])("post","/gateway/restore",e,t)},'
          'edit:function(e,t){return Object(G["a"])("post","/wifi/edit",e,t)}')
CALL = ('Object(R["a"])(o,N["a"],function(e,t){var a=t.options,i=t.postData,n=t.interfaceId;'
        'return mt.wifi.form.edit(n,i,a)})')


class Tests(unittest.TestCase):
    def test_fixed_reads_and_http_sites(self):
        from verify_frontend import verify_http_sites
        source = 'about:function(e){return Object(G["a"])("get","/gateway/about",{},e)}'
        reads = {"about": {"path": "/gateway/about"}}
        self.assertEqual(verify_http_sites(source, reads), {"http_sites": 1, "verified_read_paths": 1})
        for changed in (source.replace("/about", "/other"), source.replace('"get"', '"post"'),
                        source.replace('about",', 'about".concat(e),'), source + source, "",
                        source + 'Object(H["a"])("get","/private",{})',
                        source + 'Object(G["a"])("get","/private",{})'):
            with self.assertRaises(ValueError):
                verify_http_sites(changed, reads)

    def test_log_http_sites_include_unqualified_branch(self):
        from verify_frontend import verify_http_sites
        for name in ("save", "clear"):
            source = ('log_NAME:function(e,t){return e?Object(G["a"])("post","/service/log/NAME?logName=".concat(e),{},t)'
                      ':Object(G["a"])("post","/service/log/NAME",{},t)}').replace("NAME", name)
            self.assertEqual(verify_http_sites(source, {})["http_sites"], 2)
            for changed in (source.replace('logName=', 'other='), source.replace('):Object', '):other'),
                            source.replace('):Object(G["a"])("post"', '):Object(G["a"])("get"'),
                            source.replace(f'/{name}"', '/other"'), source.split('):Object')[0] + ')}'):
                with self.assertRaises(ValueError):
                    verify_http_sites(changed, {})

    def test_experimental_routes_match_inventory(self):
        from verify_frontend import experimental_read_routes
        routes = experimental_read_routes()
        self.assertEqual(len(routes), 41)
        self.assertEqual(sum(method == "post" for method, _ in routes.values()), 5)
        self.assertEqual(routes["ssid_get"], ("get", "/wifi/{0}/ssid/{1}"))
        self.assertNotIn("log_clear", routes)

    def test_experimental_routes_verify_parameter_order_and_method(self):
        from verify_frontend import verify_experimental_reads
        routes = {"ssid_get": ("get", "/wifi/{0}/ssid/{1}"), "query": ("post", "/service/query")}
        wifi = 'ssid_get:function(i,s,o){return Object(G["a"])("get","/wifi/".concat(i,"/ssid/").concat(s),{},o)}'
        query = 'query:function(o){return Object(G["a"])("post","/service/query",{},o)}'
        source = wifi + "," + query
        self.assertEqual(verify_experimental_reads(source, routes), 2)
        for changed in (wifi, query, source + wifi, source.replace("i,s,o", "s,i,o"),
                        source.replace("i,s,o", "i,i,o"), source.replace("concat(s)", "concat(x)"),
                        source.replace("/ssid/", "/other/"), source.replace('"post"', '"get"')):
            with self.assertRaises(ValueError):
                verify_experimental_reads(changed, routes)

    def test_order_and_no_execution(self):
        source = SOURCE + CALL + 'throw new Error("private-label");'
        self.assertEqual(inspect_bundle(source, CATALOG, PENDING), {"edit": ["interfaceId", "postData"]})
        self.assertEqual(inspect_bundle(SOURCE, CATALOG, PENDING), {"edit": None})

    def test_reject_drift(self):
        for source in (SOURCE.replace("/wifi/restore", "/gateway/restore"),
                       SOURCE.replace("post", "put"), SOURCE + SOURCE, SOURCE + CALL + CALL,
                       SOURCE + CALL.replace("postData", "privateLabel")):
            with self.assertRaises(ValueError):
                inspect_bundle(source, CATALOG, PENDING)

    def test_names_with_multiple_definitions(self):
        with self.assertRaises(ValueError):
            inspect_bundle(SOURCE, CATALOG, {"wifi": {"restore": "未確認"}})

    def test_pending_only(self):
        pending = {r["name"]: r["frontend_arguments"] for r in coverage(unverified_only=True)["operations"]}
        self.assertEqual(pending, FRONTEND_ARGUMENTS)
        self.assertEqual(pending["ssid_accesscontrol_active"], ["interfaceId", "ssid", "activeData"])
        self.assertEqual(pending["parentalcontrol_filter_delete"], ["categoryId", "filterId"])
        self.assertIsNone(pending["managed_services_trust_computer_delete"])
        self.assertTrue(all("frontend_arguments" not in row for row in coverage()["operations"]
                            if row["status"] != "unverified"))


class UIEvidenceTests(unittest.TestCase):
    store = 'aa01:function(e,t,a){var N=a("7921");' + CALL + '}'
    screen = (',bb02:function(e,t,a){var x=(a("abcd"),a("7921")),y=a("2f62");'
              'Object(y["b"])({EDIT:x["a"],OTHER:x["b"]});this.EDIT({});e.EDIT({})}')
    fields = {"edit": ["interfaceId", "postData"]}

    def test_direct_dispatch_separate_from_mapped_calls(self):
        from verify_frontend import inspect_ui_calls
        src = self.store + self.screen + (',cc03:function(e,t,a){var d=a("7921");'
                                        's.dispatch(d["a"]);s.dispatch(d["a"],{});s.dispatch(d["b"])}')
        self.assertEqual(inspect_ui_calls(src, self.fields), {"edit": 2})
        self.assertEqual(inspect_ui_calls(src, self.fields, direct=True), {"edit": 2})
        self.assertEqual(inspect_ui_calls(src, {}, direct=True, catalog=CATALOG), {"wifi": {"edit": 2}})
        for invalid in (src.replace('d=a("7921")', 'd=a("abcd")'), src.replace('d["a"]', 'dynamicKey')):
            with self.assertRaises(ValueError):
                inspect_ui_calls(invalid, self.fields, direct=True)

    def test_dispatch_state_only_requires_complete_action(self):
        from verify_frontend import inspect_ui_calls, inspect_state_dispatches
        src = (self.store + ',7921:function(e,t,a){a.d(t,"j",function(){return g});var g="changeModeScreen"},'
               'bb02:function(e,t,a){var N=a("7921");Object(R["a"])(i,N["j"],function(e,t){'
               'var a=e.commit;a(M["Bb"],t)});s.dispatch(N["j"],1);s.dispatch(N["j"],2);s.dispatch(N["a"])}')
        keys = []
        direct = inspect_ui_calls(src, {}, catalog=CATALOG, direct=True, state_keys=keys)
        self.assertEqual(direct, {"wifi": {"edit": 1}})
        self.assertEqual(inspect_state_dispatches(src, keys), {"changeModeScreen": 2})
        for invalid in (src.replace('],t)}', '],t);extra()}'), src.replace("return g", "return x"),
                        src.replace('var g=', 'var g="other",g='), src + "," + src):
            with self.assertRaises(ValueError):
                inspect_state_dispatches(invalid, keys)

    def test_isolated_imports_and_calls(self):
        from verify_frontend import inspect_ui_calls
        source = self.store + self.screen + ',cc03:function(e,t,a){this.EDIT({})}'
        self.assertEqual(inspect_ui_calls(source, self.fields), {"edit": 2})
        self.assertEqual(inspect_ui_calls(source.replace(".EDIT(", ".OTHER("), self.fields), {"edit": 0})
        for old in ('a("2f62")', 'a("7921")', 'x["a"]', 'y["b"]'):
            self.assertEqual(inspect_ui_calls(self.store + self.screen.replace(old, 'a("ffff")'), self.fields), {})

    def test_ambiguous_or_missing_mapping_source(self):
        from verify_frontend import inspect_ui_calls
        for source in (self.store.replace("7921", "9999"), self.store + "," + self.store,
                       self.store + self.screen.replace("OTHER:", "EDIT:")):
            with self.assertRaises(ValueError):
                inspect_ui_calls(source, self.fields)

    def test_coverage_distinguishes_unmapped_from_unused(self):
        rows = {row["name"]: row for row in coverage(unverified_only=True)["operations"]}
        self.assertEqual(rows["user_validate"]["mapped_ui_call_sites"], 1)
        self.assertEqual(rows["restartIfList"]["mapped_ui_call_sites"], 0)
        self.assertIsNone(rows["led_update"]["mapped_ui_call_sites"])
        self.assertIsNotNone(rows["led_update"]["frontend_arguments"])
        self.assertIsNone(rows["managed_services_trust_computer_delete"]["mapped_ui_call_sites"])
        operations = coverage()["operations"]
        self.assertTrue(all("mapped_ui_call_sites" in row for row in operations))
        counts = {(row["section"], row["name"]): row["mapped_ui_call_sites"] for row in operations}
        self.assertEqual(counts["gateway", "restore"], 1)
        self.assertIsNone(counts["wifi", "restore"])
        self.assertEqual(counts["wifi", "ssid_bandsteering_update"], 4)
        self.assertEqual(counts["security", "firewall_ipv4_rule_delete"], 0)

    def test_dollar_import_and_section_collision(self):
        from verify_frontend import inspect_ui_calls
        store = self.store.replace("wifi.form.edit", "gateway.form.restore").replace(
            "function(e,t){var a=t.options", "function(e){var a=t.options")
        screen = self.screen.replace('y=a("2f62")', '$=a("2f62")').replace('Object(y', 'Object($')
        result = inspect_ui_calls(store + screen, {}, catalog=CATALOG)
        self.assertEqual(result, {"gateway": {"restore": 2}, "wifi": {"restore": None, "edit": None}})
        with self.assertRaises(ValueError):
            inspect_ui_calls(store.replace("gateway.form", "other.form") + screen, {}, catalog=CATALOG)


class BindingTests(unittest.TestCase):
    def test_branch_and_empty_body(self):
        from verify_frontend import inspect_bindings
        source = ('log_clear:function(e,t){return e?Object(G["a"])("post","/service/log/clear?logName=".concat(e),{},t)'
                  ':Object(G["a"])("post","/service/log/clear",{},t)}')
        self.assertEqual(inspect_bindings(source, {"log_clear": ["type"]}), {"log_clear": [
            {"url_arguments": ["type"], "body_argument": "empty_object"},
            {"url_arguments": [], "body_argument": "empty_object"}]})

    def test_unknown_argument_or_expression_rejected(self):
        from verify_frontend import inspect_bindings
        fields = {"edit": ["postData"]}
        for source in (SOURCE + SOURCE, "", SOURCE.replace('edit",e,t', 'edit",t,e'),
                       SOURCE.replace('edit",e,t', 'edit",make(e),t'),
                       SOURCE.replace('edit",e,t', 'edit",unknown,t')):
            with self.assertRaises(ValueError):
                inspect_bindings(source, fields)
        self.assertEqual(inspect_bindings(SOURCE, fields)["edit"],
                         [{"url_arguments": [], "body_argument": "postData"}])

    def test_pending_only_and_argument_positions(self):
        from inventory import FRONTEND_BINDINGS
        rows = {row["name"]: row["frontend_bindings"] for row in coverage(unverified_only=True)["operations"]}
        self.assertEqual(rows, FRONTEND_BINDINGS)
        self.assertEqual(rows["ssid_accesscontrol_active"],
                         [{"url_arguments": ["interfaceId", "ssid"], "body_argument": "activeData"}])
        self.assertEqual(rows["managed_sites_trust_computer_delete"][0]["body_argument"], "options")
        self.assertIsNone(rows["managed_services_trust_computer_delete"][0]["body_argument"])
        self.assertTrue(all("frontend_bindings" not in row for row in coverage()["operations"]
                            if row["status"] != "unverified"))
        rows["log_clear"].clear()
        self.assertEqual(len(FRONTEND_BINDINGS["log_clear"]), 2)


class MenuTests(unittest.TestCase):
    source = ('r=fe["qb"].ROUTER,b=fe["qb"].BRIDGE,u=fe["ub"].ADMIN,'
              '{path:fe["b"].HOME.url,component:x,activeMode:[r,b],roles:[u],show:!0}')
    catalog = {"HOME": {"menus": ["A"], "menu_conditions": {
        "A": {"modes": ["ROUTER", "BRIDGE"], "roles": ["ADMIN"]}}}}

    def test_navigation_requires_complete_route_classification(self):
        from verify_frontend import inspect_menus, verify_menus
        source = "".join(
            'uNAMESPACE=NAMESPACE["ub"].ADMIN,{path:NAMESPACE["b"].LOGIN.url,name:"login",component:x,activeMode:[],roles:[],show:!1},'
            '{path:NAMESPACE["b"].HOMEPAGE.url,name:"vhome",component:x,activeMode:[],roles:[uNAMESPACE],show:!0},'
            '{path:NAMESPACE["b"].LAN.url,show:!0,activeMode:[],roles:[uNAMESPACE],redirect:{name:"lan"},children:['
            '{path:NAMESPACE["b"].LANSETTING.url,name:"lan",component:x,show:!0,activeMode:[],roles:[uNAMESPACE]}]},'
            '{path:NAMESPACE["b"].NOT_FOUND.url,name:"notfound",redirect:{name:"vhome"},show:!1}'.replace("NAMESPACE", ns)
            for ns in ("fe", "pe"))
        nav = {}
        pages = inspect_menus(source, navigation=nav)
        catalog = {k: {"menus": ["A", "B"], "menu_conditions": v} for k, v in pages.items()}
        self.assertEqual(verify_menus(source, catalog, nav), 2)
        self.assertEqual(nav["A"]["parent_redirects"]["LAN"]["child_screen"], "LANSETTING")
        for changed in (source.replace('name:"lan"', 'name:"other"', 1),
                        source.replace('name:"vhome"', 'name:"other"', 1),
                        source.replace("LOGIN.url", "OTHER.url", 1),
                        source + '{path:fe["b"].EXTRA.url,show:!1}'):
            with self.assertRaises(ValueError):
                verify_menus(changed, catalog, nav)

    def test_literal_menu(self):
        from verify_frontend import verify_menus
        self.assertEqual(verify_menus(self.source, self.catalog), 1)

    def test_parent_and_leaf_conditions_remain_separate(self):
        from verify_frontend import inspect_menus
        aliases, leaf = self.source.split("{path:", 1)
        source = (aliases + '{path:fe["b"].LAN.url,redirect:{name:"home"},show:!0,'
                  'roles:[u],activeMode:[r],wanType:fe["xb"].IPV4,children:[{path:' + leaf + ']}')
        page = inspect_menus(source)["HOME"]["A"]
        self.assertEqual(page["parent"], {"name": "LAN", "roles": ["ADMIN"],
                                          "modes": ["ROUTER"], "wan_type": "IPV4"})
        self.assertNotIn("wan_type", page)
        self.assertEqual(page["modes"], ["ROUTER", "BRIDGE"])
        for broken in (source.replace("IPV4", "UNKNOWN"), source.replace("roles:[u]", "roles:[b]", 1),
                       source.replace("]}", ",other]}"), source + source[len(aliases):]):
            with self.assertRaises(ValueError):
                inspect_menus(broken)

    def test_condition_drift_and_unknown_aliases(self):
        from verify_frontend import verify_menus
        for changed in ("[r]", "[r,r]", "[u]", "[r,missing]", "computed"):
            with self.assertRaises(ValueError):
                verify_menus(self.source.replace("[r,b]", changed), self.catalog)
        with self.assertRaises(ValueError):
            verify_menus(self.source, {"HOME": dict(self.catalog["HOME"], menus=[])})


class AccountFormTests(unittest.TestCase):
    source = (
        'user_validate:function(e){var a={};return a={type:n["sb"].WEB,userName:e.userName,password:c},a},'
        'change_password:function(e){var a=e.userName===e.originUserName,r=e.userName;a||(r=e.originUserName);'
        'var x=1,h={userName:e.userName,oldPassword:d,newPassword:_,level:p,type:n["sb"].WEB};'
        'return a||(h.oldUserName=r),h},'
        'var t=m["a"].gateway_account_ex.user_validate({userName:u,password:q});'
        'e.USER_VALIDATE({type:t.type,postData:t,options:{}});'
        'var e=this,t=m["a"].gateway_account_ex.change_password({userName:u,newPassword:q});'
        'this.USER_CHANGE_PASSWORD({type:t.type,postData:t,options:{}})'
    )

    def test_form_fields_and_dispatch_must_both_match(self):
        from inventory import FRONTEND_FORMS
        from verify_frontend import verify_account_forms
        verify_account_forms(self.source, FRONTEND_FORMS)
        for old, new in (("password:c", "private_label:c"), ("level:p,", ""),
                         ("oldUserName", "otherName"), ("===", "!=="), ("postData:t", "postData:u"),
                         ("password:c", "password:'private-label'")):
            with self.subTest(old=old), self.assertRaises(ValueError) as caught:
                verify_account_forms(self.source.replace(old, new), FRONTEND_FORMS)
            self.assertNotIn("private", str(caught.exception))
        with self.assertRaises(ValueError):
            verify_account_forms(self.source * 2, FRONTEND_FORMS)
