import { importShared } from './__federation_fn_import-deaf962a.js';
import { a as Console } from './console-cf441504.js';
import { _ as _export_sfc } from './_plugin-vue_export-helper-1351c49f.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,openBlock:_openBlock,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = { class: "avh-apppage" };
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "apppage",
  props: {
    initialConfig: { default: () => ({}) },
    api: { default: () => ({ get: () => Promise.reject(new Error("宿主 api 不可用")), post: () => Promise.reject(new Error("宿主 api 不可用")) }) },
    pluginId: { default: "" },
    sourcePluginId: { default: "" },
    nativeSubscribe: { type: [Function, null], default: null },
    show_switch: { type: Boolean, default: false },
    navKey: { default: "main" }
  },
  setup(__props) {
    return (_ctx, _cache) => {
      return _openBlock(), _createElementBlock("div", _hoisted_1, [
        _createVNode(Console, {
          mode: "data",
          standalone: "",
          api: _ctx.api,
          "plugin-id": _ctx.pluginId,
          "source-plugin-id": _ctx.sourcePluginId,
          "native-subscribe": _ctx.nativeSubscribe,
          show_switch: _ctx.show_switch,
          "initial-config": _ctx.initialConfig
        }, null, 8, ["api", "plugin-id", "source-plugin-id", "native-subscribe", "show_switch", "initial-config"])
      ]);
    };
  }
});

const apppage = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-40dd64b6"]]);

export { apppage as default };
