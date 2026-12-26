import {api, scope, state} from './workspace';

// One local read on startup. The first visit can use it while it is still fresh.
let prepared = null;
function path(period, env, source, channel) {
  const params = new URLSearchParams({env, period, overview:'true', source, channel});
  return scope('/assisted?' + params);
}

export function prepareAssistedOverview() {
  const period = state.period.slice(0, 4) + '-' + (state.contextPreferences.month || state.period.slice(5, 7));
  const url = path(period, 'beta-producao', 'api', 'all');
  const preview = {url, user:state.session.user.id, started:Date.now(), request:api(url)};
  prepared = preview;
  preview.request.catch(() => { if (prepared === preview) prepared = null; });
}

export function readAssistedOverview(period, env, source, channel) {
  const url = path(period, env, source, channel);
  const entry = prepared;
  prepared = null;
  if (entry?.user === state.session.user.id && entry.url === url && Date.now() - entry.started < 15000) {
    return entry.request;
  }
  return api(url);
}
