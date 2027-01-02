import { importShared } from './__federation_fn_import-deaf962a.js';
import { s as subdirIssue, a as storageDraft, p as previewStorage, b as storageRecommended, c as storageDirectories, l as loadStorage, d as storageLoadError, e as storageLoading, f as storageLoaded, g as storageBinding, h as storageSaving, i as storageReceipt, j as storageSaveError, k as storageMediaSource, m as storageDirty, n as saveStorage } from './storagedraft-f381176c.js';
import { h as hostToast } from './usepluginapi-d37b7a4a.js';
import { _ as _export_sfc } from './_plugin-vue_export-helper-1351c49f.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {resolveComponent:_resolveComponent,createVNode:_createVNode,createTextVNode:_createTextVNode,withCtx:_withCtx,unref:_unref,toDisplayString:_toDisplayString,openBlock:_openBlock,createBlock:_createBlock,createCommentVNode:_createCommentVNode,createElementBlock:_createElementBlock,createElementVNode:_createElementVNode,Fragment:_Fragment} = await importShared('vue');

const _hoisted_1 = {
  key: 1,
  class: "text-caption text-medium-emphasis mb-3"
};
const _hoisted_2 = {
  key: 0,
  class: "mt-1"
};
const _hoisted_3 = { class: "avh-grid mb-3" };
const _hoisted_4 = { class: "avh-storage-preview mb-3" };
const _hoisted_5 = { class: "avh-storage-preview__row" };
const _hoisted_6 = { class: "text-caption text-medium-emphasis" };
const _hoisted_7 = {
  key: 0,
  class: "avh-storage-preview__row"
};
const _hoisted_8 = { class: "text-caption text-medium-emphasis" };
const _hoisted_9 = {
  key: 1,
  class: "avh-storage-preview__row"
};
const _hoisted_10 = { class: "text-caption text-medium-emphasis" };
const _hoisted_11 = { class: "mb-3" };
const _hoisted_12 = {
  key: 0,
  class: "avh-storage-advanced mt-2"
};
const _hoisted_13 = { class: "avh-storage-actions mb-2" };
const _hoisted_14 = {
  key: 0,
  class: "text-caption text-medium-emphasis"
};
const _hoisted_15 = { class: "avh-storage-source text-caption text-medium-emphasis mb-2" };
const {computed,onMounted,ref} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "storagepanel",
  props: {
    api: { default: null },
    toast: {}
  },
  setup(__props) {
    const props = __props;
    const t = hostToast(props.toast);
    const draft = storageDraft;
    const directories = storageDirectories;
    const recommended = storageRecommended;
    const binding = storageBinding;
    const mediaSource = storageMediaSource;
    const loaded = storageLoaded;
    const loading = storageLoading;
    const saving = storageSaving;
    const loadError = storageLoadError;
    const saveError = storageSaveError;
    const receipt = storageReceipt;
    const advancedOpen = ref(false);
    const downloadIssue = computed(() => subdirIssue(draft.value.avDownloadSubdir, "AV 下载子目录"));
    const libraryIssue = computed(() => subdirIssue(draft.value.avLibrarySubdir, "AV 整理子目录"));
    const preview = computed(() => previewStorage(draft.value, directories.value, recommended.value));
    const showRecommended = computed(() => draft.value.mpDirectory === "auto" && !!recommended.value?.selected);
    const derivedDownloadLabel = computed(() => preview.value.mode === "explicit" ? "MP 目录推导下载" : "选择该目录后下载");
    const libraryLabel = computed(() => {
      if (preview.value.mode !== "explicit") return "选择该目录后整理";
      return draft.value.advancedPaths ? "MP 目录推导整理" : "硬链接整理";
    });
    const directoryItems = computed(() => {
      const items = [
        { value: "auto", title: "自动匹配（按现有旧路径推荐，仅推荐不切换）" }
      ];
      for (const dir of directories.value) {
        items.push({ value: dir.value, title: dir.title });
      }
      items.push({ value: "off", title: "关闭（继续使用旧手写路径）" });
      const current = String(draft.value.mpDirectory || "").trim();
      if (current && !items.some((item) => item.value === current)) {
        items.splice(items.length - 1, 0, { value: current, title: `${current}（当前目录已不存在）` });
      }
      return items;
    });
    function patch(key, value) {
      draft.value = { ...draft.value, [key]: value };
    }
    function pickDirectory(value) {
      patch("mpDirectory", String(value ?? "auto").trim() || "auto");
    }
    function useRecommended() {
      const selected = recommended.value?.selected;
      const token = selected?.value || "";
      if (!token) return;
      patch("mpDirectory", token);
      t.info(`已选择 ${selected?.label || selected?.title || token}，保存后生效`);
    }
    async function refresh() {
      const hadDraft = storageDirty.value;
      await loadStorage(props.api, true);
      if (hadDraft && !loadError.value) {
        t.info("已重新读取 MoviePilot 目录，未保存改动已恢复为已保存值");
      }
    }
    async function save() {
      if (saving.value) return;
      const result = await saveStorage(props.api);
      if (result.ok) {
        t.success(result.message);
        return;
      }
      t.warning(result.message);
    }
    onMounted(() => {
      void loadStorage(props.api);
    });
    return (_ctx, _cache) => {
      const _component_v_icon = _resolveComponent("v-icon");
      const _component_v_card_title = _resolveComponent("v-card-title");
      const _component_v_card_subtitle = _resolveComponent("v-card-subtitle");
      const _component_v_card_item = _resolveComponent("v-card-item");
      const _component_v_btn = _resolveComponent("v-btn");
      const _component_v_alert = _resolveComponent("v-alert");
      const _component_v_select = _resolveComponent("v-select");
      const _component_v_text_field = _resolveComponent("v-text-field");
      const _component_v_switch = _resolveComponent("v-switch");
      const _component_v_divider = _resolveComponent("v-divider");
      const _component_v_card_text = _resolveComponent("v-card-text");
      const _component_v_card = _resolveComponent("v-card");
      return _openBlock(), _createBlock(_component_v_card, {
        variant: "tonal",
        class: "avh-panel"
      }, {
        default: _withCtx(() => [
          _createVNode(_component_v_card_item, null, {
            prepend: _withCtx(() => [
              _createVNode(_component_v_icon, {
                icon: "mdi-folder-cog-outline",
                color: "primary"
              })
            ]),
            default: _withCtx(() => [
              _createVNode(_component_v_card_title, null, {
                default: _withCtx(() => _cache[7] || (_cache[7] = [
                  _createTextVNode("存储与目录")
                ])),
                _: 1
              }),
              _createVNode(_component_v_card_subtitle, { class: "text-caption" }, {
                default: _withCtx(() => _cache[8] || (_cache[8] = [
                  _createTextVNode(" 复用 MoviePilot「设置 → 存储与目录」；只读宿主目录配置，不修改 MoviePilot 设置。 ")
                ])),
                _: 1
              })
            ]),
            _: 1
          }),
          _createVNode(_component_v_card_text, null, {
            default: _withCtx(() => [
              _unref(loadError) ? (_openBlock(), _createBlock(_component_v_alert, {
                key: 0,
                type: "warning",
                variant: "tonal",
                density: "compact",
                class: "text-caption mb-3"
              }, {
                default: _withCtx(() => [
                  _createTextVNode(" 读取存储设置失败：" + _toDisplayString(_unref(loadError)) + " ", 1),
                  _createVNode(_component_v_btn, {
                    size: "small",
                    variant: "text",
                    color: "warning",
                    "prepend-icon": "mdi-refresh",
                    class: "ms-2",
                    loading: _unref(loading),
                    onClick: refresh
                  }, {
                    default: _withCtx(() => _cache[9] || (_cache[9] = [
                      _createTextVNode("重试")
                    ])),
                    _: 1
                  }, 8, ["loading"])
                ]),
                _: 1
              })) : _createCommentVNode("", true),
              _unref(loading) && !_unref(loaded) ? (_openBlock(), _createElementBlock("div", _hoisted_1, " 正在读取 MoviePilot 目录配置… ")) : (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                _unref(binding)?.mode === "explicit" && _unref(binding)?.error ? (_openBlock(), _createBlock(_component_v_alert, {
                  key: 0,
                  type: "warning",
                  variant: "tonal",
                  density: "compact",
                  class: "text-caption mb-3"
                }, {
                  default: _withCtx(() => [
                    _createTextVNode(_toDisplayString(_unref(binding).errorMessage || _unref(binding).error), 1)
                  ]),
                  _: 1
                })) : _createCommentVNode("", true),
                _createVNode(_component_v_select, {
                  "model-value": _unref(draft).mpDirectory,
                  items: directoryItems.value,
                  label: "MoviePilot 目录",
                  hint: "选择后：下载落到该目录的下载侧，硬链接整理落到该目录的媒体库侧",
                  "persistent-hint": "",
                  variant: "outlined",
                  density: "comfortable",
                  class: "mb-3",
                  "onUpdate:modelValue": pickDirectory
                }, null, 8, ["model-value", "items"]),
                !_unref(directories).length ? (_openBlock(), _createBlock(_component_v_alert, {
                  key: 1,
                  type: "info",
                  variant: "tonal",
                  density: "compact",
                  class: "text-caption mb-3"
                }, {
                  default: _withCtx(() => _cache[10] || (_cache[10] = [
                    _createTextVNode(" 没有读到本地 MoviePilot 目录（宿主不可用或未配置本地目录）。可保持「自动匹配」或「关闭」， 现有旧手写路径继续生效。 ")
                  ])),
                  _: 1
                })) : _createCommentVNode("", true),
                showRecommended.value ? (_openBlock(), _createBlock(_component_v_alert, {
                  key: 2,
                  type: "info",
                  variant: "tonal",
                  density: "compact",
                  class: "text-caption mb-3"
                }, {
                  default: _withCtx(() => [
                    _createTextVNode(" 按现有旧路径推荐：" + _toDisplayString(_unref(recommended)?.selected?.label || _unref(recommended)?.selected?.title || "") + "。 自动匹配只作推荐：已有旧路径保持不变，未配置时才使用推导目录。 ", 1),
                    _unref(recommended)?.downloadDir || _unref(recommended)?.libraryDir ? (_openBlock(), _createElementBlock("div", _hoisted_2, " 推导结果（选择该目录后生效）：" + _toDisplayString(_unref(recommended)?.downloadDir || "—") + " → " + _toDisplayString(_unref(recommended)?.libraryDir || "—"), 1)) : _createCommentVNode("", true),
                    _createVNode(_component_v_btn, {
                      size: "small",
                      variant: "tonal",
                      color: "primary",
                      class: "mt-2",
                      onClick: useRecommended
                    }, {
                      default: _withCtx(() => _cache[11] || (_cache[11] = [
                        _createTextVNode("使用推荐目录")
                      ])),
                      _: 1
                    })
                  ]),
                  _: 1
                })) : _createCommentVNode("", true),
                _createElementVNode("div", _hoisted_3, [
                  _createVNode(_component_v_text_field, {
                    "model-value": _unref(draft).avDownloadSubdir,
                    label: "AV 下载子目录",
                    placeholder: "成人",
                    hint: "所选目录下载根下的相对子目录；留空 = 直接用下载根",
                    "persistent-hint": "",
                    variant: "outlined",
                    density: "comfortable",
                    error: !!downloadIssue.value,
                    "error-messages": downloadIssue.value ? [downloadIssue.value] : [],
                    "onUpdate:modelValue": _cache[0] || (_cache[0] = (value) => patch("avDownloadSubdir", String(value ?? "")))
                  }, null, 8, ["model-value", "error", "error-messages"]),
                  _createVNode(_component_v_text_field, {
                    "model-value": _unref(draft).avLibrarySubdir,
                    label: "AV 整理子目录",
                    placeholder: "AV",
                    hint: "所选目录媒体库根下的相对子目录；留空 = 直接用媒体库根",
                    "persistent-hint": "",
                    variant: "outlined",
                    density: "comfortable",
                    error: !!libraryIssue.value,
                    "error-messages": libraryIssue.value ? [libraryIssue.value] : [],
                    "onUpdate:modelValue": _cache[1] || (_cache[1] = (value) => patch("avLibrarySubdir", String(value ?? "")))
                  }, null, 8, ["model-value", "error", "error-messages"])
                ]),
                _createElementVNode("div", _hoisted_4, [
                  _cache[12] || (_cache[12] = _createElementVNode("div", { class: "text-caption text-medium-emphasis mb-1" }, "保存与整理目标", -1)),
                  _createElementVNode("div", _hoisted_5, [
                    _createElementVNode("span", _hoisted_6, _toDisplayString(preview.value.mode === "explicit" && !_unref(draft).advancedPaths ? "下载保存" : "当前生效下载"), 1),
                    _createElementVNode("code", null, _toDisplayString(preview.value.effectiveDownload || "—"), 1)
                  ]),
                  preview.value.mode !== "off" && preview.value.downloadDir && preview.value.downloadDir !== preview.value.effectiveDownload ? (_openBlock(), _createElementBlock("div", _hoisted_7, [
                    _createElementVNode("span", _hoisted_8, _toDisplayString(derivedDownloadLabel.value), 1),
                    _createElementVNode("code", null, _toDisplayString(preview.value.downloadDir), 1)
                  ])) : _createCommentVNode("", true),
                  preview.value.libraryDir ? (_openBlock(), _createElementBlock("div", _hoisted_9, [
                    _createElementVNode("span", _hoisted_10, _toDisplayString(libraryLabel.value), 1),
                    _createElementVNode("code", null, _toDisplayString(preview.value.libraryDir), 1)
                  ])) : _createCommentVNode("", true),
                  _cache[13] || (_cache[13] = _createElementVNode("div", { class: "text-caption text-medium-emphasis mt-1" }, " 安全默认不变：硬链接优先、移动关闭、跨盘失败不静默降级；不会因 MoviePilot 目录的整理方式自动开启移动。 ", -1))
                ]),
                preview.value.error ? (_openBlock(), _createBlock(_component_v_alert, {
                  key: 3,
                  type: "warning",
                  variant: "tonal",
                  density: "compact",
                  class: "text-caption mb-3"
                }, {
                  default: _withCtx(() => [
                    _createTextVNode(_toDisplayString(preview.value.error), 1)
                  ]),
                  _: 1
                })) : preview.value.note && !showRecommended.value ? (_openBlock(), _createBlock(_component_v_alert, {
                  key: 4,
                  type: "info",
                  variant: "tonal",
                  density: "compact",
                  class: "text-caption mb-3"
                }, {
                  default: _withCtx(() => [
                    _createTextVNode(_toDisplayString(preview.value.note), 1)
                  ]),
                  _: 1
                })) : _createCommentVNode("", true),
                _createVNode(_component_v_switch, {
                  "model-value": _unref(draft).organizerEnabled,
                  color: "primary",
                  "hide-details": "",
                  inset: "",
                  label: "启用本地整理队列",
                  class: "mb-2",
                  "onUpdate:modelValue": _cache[2] || (_cache[2] = (value) => patch("organizerEnabled", value === true))
                }, null, 8, ["model-value"]),
                _createVNode(_component_v_switch, {
                  "model-value": _unref(draft).autoFromDownloads,
                  color: "primary",
                  "hide-details": "",
                  inset: "",
                  label: "下载完成后自动整理",
                  hint: "默认关闭；开启后只处理能核实归属的完成文件，洗版条目跳过",
                  "persistent-hint": "",
                  class: "mb-3",
                  "onUpdate:modelValue": _cache[3] || (_cache[3] = (value) => patch("autoFromDownloads", value === true))
                }, null, 8, ["model-value"]),
                _createElementVNode("div", _hoisted_11, [
                  _createVNode(_component_v_btn, {
                    variant: "text",
                    size: "small",
                    "prepend-icon": advancedOpen.value ? "mdi-chevron-up" : "mdi-chevron-down",
                    onClick: _cache[4] || (_cache[4] = ($event) => advancedOpen.value = !advancedOpen.value)
                  }, {
                    default: _withCtx(() => _cache[14] || (_cache[14] = [
                      _createTextVNode("高级覆盖（旧手写路径）")
                    ])),
                    _: 1
                  }, 8, ["prepend-icon"]),
                  advancedOpen.value ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
                    _createVNode(_component_v_switch, {
                      "model-value": _unref(draft).advancedPaths,
                      color: "primary",
                      "hide-details": "",
                      inset: "",
                      label: "启用高级覆盖",
                      hint: "开启后旧保存目录与旧整理目录（非空时）重新优先于 MP 目录推导",
                      "persistent-hint": "",
                      class: "mb-3",
                      "onUpdate:modelValue": _cache[5] || (_cache[5] = (value) => patch("advancedPaths", value === true))
                    }, null, 8, ["model-value"]),
                    _createVNode(_component_v_text_field, {
                      "model-value": _unref(draft).savePath,
                      label: "旧下载保存目录",
                      placeholder: "/vol4/1000/qb下载2/成人",
                      hint: "旧配置原样保留；显式选择 MP 目录后默认由目录推导，开启高级覆盖时旧路径优先",
                      "persistent-hint": "",
                      variant: "outlined",
                      density: "comfortable",
                      clearable: "",
                      class: "mb-2",
                      "onUpdate:modelValue": _cache[6] || (_cache[6] = (value) => patch("savePath", String(value ?? "")))
                    }, null, 8, ["model-value"]),
                    _cache[15] || (_cache[15] = _createElementVNode("div", { class: "text-caption text-medium-emphasis" }, " 关闭高级覆盖时，旧路径仍保存在插件里：自动匹配或关闭 MP 目录绑定时继续生效， 显式选择 MP 目录后由推导值覆盖（不会写回旧配置）；旧整理库/收件目录同样保留在整理设置中。 ", -1))
                  ])) : _createCommentVNode("", true)
                ]),
                _createElementVNode("div", _hoisted_13, [
                  _createVNode(_component_v_btn, {
                    color: "primary",
                    variant: "flat",
                    "prepend-icon": "mdi-content-save-outline",
                    loading: _unref(saving),
                    disabled: !_unref(loaded) || _unref(saving),
                    onClick: save
                  }, {
                    default: _withCtx(() => _cache[16] || (_cache[16] = [
                      _createTextVNode("保存存储设置")
                    ])),
                    _: 1
                  }, 8, ["loading", "disabled"]),
                  _createVNode(_component_v_btn, {
                    variant: "tonal",
                    "prepend-icon": "mdi-refresh",
                    loading: _unref(loading),
                    onClick: refresh
                  }, {
                    default: _withCtx(() => _cache[17] || (_cache[17] = [
                      _createTextVNode("刷新目录")
                    ])),
                    _: 1
                  }, 8, ["loading"]),
                  _unref(receipt) ? (_openBlock(), _createElementBlock("span", _hoisted_14, _toDisplayString(_unref(receipt)), 1)) : _createCommentVNode("", true)
                ]),
                _unref(saveError) ? (_openBlock(), _createBlock(_component_v_alert, {
                  key: 5,
                  type: "error",
                  variant: "tonal",
                  density: "compact",
                  class: "text-caption mb-3"
                }, {
                  default: _withCtx(() => [
                    _createTextVNode(_toDisplayString(_unref(saveError)), 1)
                  ]),
                  _: 1
                })) : _createCommentVNode("", true),
                _createVNode(_component_v_divider, { class: "my-4" }),
                _cache[18] || (_cache[18] = _createElementVNode("div", { class: "text-subtitle-2 mb-1" }, "媒体识别源（JavDB）", -1)),
                _cache[19] || (_cache[19] = _createElementVNode("div", { class: "text-caption text-medium-emphasis mb-2" }, " 插件已向 MoviePilot 注册 JavDB 媒体源，并提供识别、搜索、详情、NFO 与图片钩子； 这些钩子只在来源为 javdb 时生效，不会影响 TMDB 等内置来源。 ", -1)),
                _createElementVNode("ul", _hoisted_15, [
                  _createElementVNode("li", null, "识别来源配置：" + _toDisplayString(_unref(mediaSource)?.recognizeSource || "未读取"), 1),
                  _createElementVNode("li", null, "搜索来源配置：" + _toDisplayString(_unref(mediaSource)?.searchSource || "未读取"), 1),
                  _createElementVNode("li", null, "「优先使用插件识别」：" + _toDisplayString(_unref(mediaSource)?.pluginFirst ? "已开启" : "未开启"), 1)
                ]),
                _cache[20] || (_cache[20] = _createElementVNode("div", { class: "text-caption text-medium-emphasis" }, " 当前 MoviePilot 的通用自动识别默认仍使用其主识别源（TheMovieDb）；插件已注册 JavDB 媒体源与完整钩子， 在请求中显式指定 javdb，或宿主来源选择支持并包含 javdb 时即可命中。「优先使用插件识别」只控制辅助识别与 内置识别的先后，不会把主识别源切换成 JavDB。插件内的手动刮削与整理不依赖该开关。 ", -1))
              ], 64))
            ]),
            _: 1
          })
        ]),
        _: 1
      });
    };
  }
});

const storagepanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-8d63bd27"]]);

export { storagepanel as default };
