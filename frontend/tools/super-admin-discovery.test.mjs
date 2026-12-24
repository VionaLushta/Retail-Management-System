import assert from 'node:assert/strict';
import test from 'node:test';
import { functionalId, sortRoutes } from './super-admin-discovery.mjs';

test('functional identifiers group repeated orders while retaining role and scope',()=>{
  const first={kind:'a',label:'Order #14',href:'/app/orders/14'};
  const second={kind:'a',label:'Order #57',href:'/app/orders/57'};
  assert.equal(functionalId('/app/orders',first),functionalId('/app/orders',second));
  assert.notEqual(functionalId('/app/orders',first),functionalId('/app/orders',{...first,scope:'dialog'}));
  assert.notEqual(functionalId('/app/orders',first),functionalId('/app/orders',{...first,kind:'button'}));
});

test('audit route ordering prioritizes operational work',()=>{
  assert.deepEqual(sortRoutes(['/admin','/app/intelligence','/logistics-manager','/app/orders','/app/inventory']),
    ['/app/orders','/logistics-manager','/app/inventory','/app/intelligence','/admin']);
});
