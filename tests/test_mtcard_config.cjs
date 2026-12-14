// Exercise the shipped Vue configuration components without network or MoviePilot.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const assets = path.join(__dirname, '../plugins.v3/mtcardmanager/dist/assets');
const source = fs.readFileSync(path.join(assets, 'Workbench-BG5eNb1e.js'), 'utf8');
const part = source.slice(source.indexOf("const _sfc_main = {"), source.indexOf('const Workbench ='));
const vnode = (type, props, children) => ({ type, props: props || {}, children });
const context = {
  __mf_2: value => ({ value }),
  __mf_6: fn => ({ get value() { return fn(); } }),
  __mf_13: () => {}, __mf_14: () => {}, __mf_18: () => {},
  __mf_15: () => {}, __mf_7: vnode, __mf_12: vnode,
  __mf_17: name => name, __mf_19: fn => fn, __mf_8: () => null,
  __mf_10: vnode, __mf_11: value => value, __mf_4: String, __mf_3: value => value,
  __mf_9: vnode, __mf_16: () => [], __mf_5: 'fragment',
};
for (let n = 1; n <= 50; n++) context[`_hoisted_${n}`] = {};
const component = vm.runInNewContext(part + '\n_sfc_main', context);

function render(initialConfig, showConfig = true) {
  const emitted = [];
  const props = { api: {}, initialConfig, showConfig };
  const fn = component.setup(props, { emit: (...event) => emitted.push(event) });
  const root = fn({}, []);
  const nodes = root.children.default();
  assert.notEqual(nodes[0]?.props?.label, '启用插件');
  const window = nodes.find(node => node?.type === 'v-window');
  const settings = window.children.default().find(node => node?.props?.value === 'settings');
  const section = settings.children.default()[0];
  const card = section.children.default()[0];
  return { card, emitted };
}

const first = render({ otherSetting: 42 });
const [offSwitch, save] = first.card.children.default();
assert.equal(offSwitch.props.modelValue, false);
offSwitch.props['onUpdate:modelValue'](true);
save.props.onClick();
assert.equal(first.emitted[0][0], 'save');
assert.equal(first.emitted[0][1].enabled, true);
assert.equal(first.emitted[0][1].otherSetting, 42);
assert.equal(first.emitted[0][1].sync_interval, 30);
const previous = render({ enabled: true });
const [onSwitch, savePrevious] = previous.card.children.default();
assert.equal(onSwitch.props.modelValue, true);
onSwitch.props['onUpdate:modelValue'](false);
savePrevious.props.onClick();
assert.equal(previous.emitted[0][1].enabled, false);
const configured = render({ enabled: true, sync_interval: 0 });
configured.card.children.default()[1].props.onClick();
assert.equal(configured.emitted[0][1].sync_interval, 0);
assert.equal(render({}, false).card, null);

const configSource = fs.readFileSync(path.join(assets, 'Config-jNXxjOej.js'), 'utf8');
const configPart = configSource.slice(configSource.indexOf('const _sfc_main ='), configSource.indexOf('export {'));
let forwarded;
const config = vm.runInNewContext(configPart + '\n_sfc_main', {
  __mf_13: () => {}, __mf_15: () => {}, __mf_7: vnode, Workbench: 'workbench',
});
const configProps = { api: {}, initialConfig: { enabled: true, otherSetting: 7 } };
const configRender = config.setup(configProps, { emit: (...args) => { forwarded = args; } });
const child = configRender({ $emit() {} }, []);
assert.equal(child.props.showConfig, true);
assert.equal(child.props.initialConfig, configProps.initialConfig);
child.props.onSave({ enabled: false });
assert.equal(forwarded[0], 'save');
assert.equal(forwarded[1].enabled, false);
console.log('Config switch default, preservation and save forwarding verified');
