// Build the scoped theme for the existing federated Workbench bundle.
const fs = require('node:fs');
const path = require('node:path');

const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8').replace(/\r\n/g, '\n').trimEnd();
const output = path.join(__dirname, '../../plugins.v3/mtcardmanager/dist/assets/Workbench-eMOfdwFg.css');
fs.writeFileSync(output, `${read('base.css')}\n\n${read('theme.css')}\n`, 'utf8');
console.log('Built scoped MtCardManager theme');
