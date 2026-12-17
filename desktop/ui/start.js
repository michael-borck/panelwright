const { core, event } = window.__TAURI__;
const at = id => document.getElementById(id);

async function start() {
  at('failed').hidden = true; at('main').className = 'busy';
  at('now').textContent = 'Opening…';
  try {
    location.replace(await core.invoke('start'));  // to Panelwright's own page
  } catch (why) {
    at('now').textContent = at('first').hidden ? 'Panelwright could not open.'
      : 'Panelwright could not finish setting up. Check that you are on the internet, then try again.';
    at('main').className = ''; at('first').hidden = true;
    at('why').textContent = why; at('failed').hidden = false;
  }
}

event.listen('status', e => { at('now').textContent = e.payload; at('first').hidden = false; }).then(start);
at('again').onclick = start;
