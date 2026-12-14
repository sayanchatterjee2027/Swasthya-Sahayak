const fs = require('node:fs'), vm = require('node:vm'), assert = require('node:assert/strict');
const {test} = require('node:test');
const index = fs.readFileSync('frontend/index.html', 'utf8');
test('Users Authentication labels doctor workers without changing authorization roles', () => {
  const source = index.match(/function adminUserRoleLabel\(u\) \{[\s\S]*?\n\}/)[0];
  const label = vm.runInNewContext(source+'\nadminUserRoleLabel');
  assert.equal(label({role:'healthcare_worker',worker_type:'doctor'}), 'Doctor');
  assert.equal(label({role:'healthcare_worker',worker_type:'nurse'}), 'healthcare worker');
  assert.equal(label({role:'healthcare_worker'}), 'healthcare worker');
  assert.equal(label({role:'patient'}), 'patient');
  assert.equal(label({role:'admin'}), 'admin');
  assert.ok(index.includes('<td>${esc(adminUserRoleLabel(u))}</td>'));
  assert.ok(index.includes("u.role === 'healthcare_worker' && u.is_active"));
});
