import { createHash } from 'node:crypto';

export const priority = [
  /^\/app\/orders/, /^\/logistics-manager/, /^\/app\/(products|inventory)/,
  /^\/app\/(customers|users)/, /^\/(operational-invoices|app\/invoices)/,
  /^\/admin\/(messages|notifications)/, /^\/app\/intelligence/,
];

export function sortRoutes(paths) {
  const rank = path => {
    const match = priority.findIndex(pattern => pattern.test(path));
    return match < 0 ? priority.length : match;
  };
  return [...paths].sort((a,b)=>rank(a)-rank(b) || a.localeCompare(b));
}

export function routeTemplate(route) {
  return route.split('/').map(part => /^\d+$/.test(part) ||
    /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(part) ? '{id}' : part).join('/');
}

export function functionalId(route, control) {
  const normalize = value => value?.replace(/\b\d+\b/g,'{id}').replace(/\s+/g,' ').trim() || '';
  const key = [normalize(route),control.scope || 'page',control.role || control.kind,
    control.testId || normalize(control.label),normalize(control.href)];
  return 'SA-F-'+createHash('sha256').update(JSON.stringify(key)).digest('hex').slice(0,20);
}

export async function scanControls(page, scope='page', container) {
  const root=container || page.locator(scope==='dialog' ? 'dialog[open], [role="dialog"]' : 'body').first();
  const controls=await root.evaluate((root,scope)=>{
    return Array.from(root.querySelectorAll('button,a[href],input:not([type="hidden"]),select,textarea,summary,form,[role="tab"]'))
      .filter(node=>node.getClientRects().length)
      .map(node=>{
        const names=(node.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>document.getElementById(id)?.textContent).filter(Boolean);
        const label=(node.getAttribute('aria-label') || names.join(' ') ||
          (node.labels ? Array.from(node.labels).map(label=>{
            const copy=label.cloneNode(true);
            copy.querySelectorAll('input,select,textarea,button').forEach(child=>child.remove());
            return copy.textContent;
          }).join(' ') : '') || (node.matches('form') ? node.querySelector('h2,h3,legend')?.textContent : node.textContent) ||
          node.placeholder || node.name || '').trim().replace(/\s+/g,' ').slice(0,120);
        return {scope,kind:node.tagName.toLowerCase(),role:node.getAttribute('role'),label,
          testId:node.dataset.testid,href:node.getAttribute('href'),disabled:node.matches(':disabled'),
          repeatedRow:!!node.closest('tbody tr'),options:node.matches('select') ?
            [...node.options].map(option=>({value:option.value,label:option.label,disabled:option.disabled})) : undefined};
      });
  },scope);
  const route=new URL(page.url()).pathname;
  return controls.map(control=>({...control,functionalId:functionalId(route,control)}));
}

export async function probeDisclosures(page, capture) {
  const locators=await page.locator('main details > summary').all();
  for (const summary of locators) {
    if (!await summary.isVisible()) continue;
    const parent=summary.locator('..');
    if (await parent.getAttribute('open') !== null) continue;
    await summary.click();
    if (await parent.getAttribute('open') === null) throw new Error('Disclosure did not open');
    await capture(parent,(await summary.innerText()).trim());
    await summary.click();
    if (await parent.getAttribute('open') !== null) throw new Error('Disclosure did not close');
  }
}


export async function inspectDialogs(page, labels, capture) {
  for (const label of labels) {
    const opener=page.getByRole('button',{name:label,exact:true}).first();
    if (!await opener.count() || !await opener.isVisible() || !await opener.isEnabled()) continue;
    await opener.click();
    const dialog=page.getByRole('dialog').first();
    await dialog.waitFor();
    await capture(dialog,label);
    const close=dialog.getByRole('button',{name:/^close dialog$|^close$|^cancel$/i}).first();
    if (await close.count()) await close.click();
    else await page.keyboard.press('Escape');
    await dialog.waitFor({state:'hidden'});
  }
}
