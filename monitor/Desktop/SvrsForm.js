// Executed only in the official top-level document. The browser owns the form,
// cookies, antiforgery fields and the action specified by the live portal.
function svrsFormStep(key, phase) {
    const visible = node => node && node.getClientRects().length && getComputedStyle(node).visibility !== 'hidden';
    const enabled = node => visible(node) && !node.matches(':disabled,[aria-disabled="true"],.disabled');
    const sameOrigin = url => new URL(url || location.href, location.href).origin === location.origin;
    const challenge = [...document.querySelectorAll('iframe[src*="bframe"],input[name*="captcha" i]:not([type="hidden"])')].some(visible);
    if (challenge) return 'interaction';
    if (phase === 'lookup') {
        const fields = [...document.querySelectorAll('input[id="ChaveAcessoDfe"]')].filter(enabled);
        if (fields.length !== 1) return fields.length ? 'changed' : 'wait';
        const field = fields[0];
        const actions = [...(field.form || document).querySelectorAll('button[type="submit"].btn-primary')].filter(enabled);
        if (actions.length !== 1) return actions.length ? 'changed' : 'wait';
        const button = actions[0];
        if (button.form !== field.form || !sameOrigin(button.getAttribute('formaction') || field.form?.action)) return 'changed';
        field.value = key;
        field.dispatchEvent(new Event('input', {bubbles: true}));
        field.dispatchEvent(new Event('change', {bubbles: true}));
        if (field.value.replace(/\s/g, '') !== key || !field.checkValidity()) return 'changed';
        if (field.form?.target === '_blank') field.form.target = '_self';
        if (button.formTarget === '_blank') button.formTarget = '_self';
        button.click();
        return 'submitted';
    }
    if (phase === 'export') {
        const matches = [...document.querySelectorAll('[id="btnExportar"]')].filter(enabled);
        if (matches.length > 1) return 'changed';
        if (matches.length === 1) {
            const control = matches[0];
            const href = control.getAttribute('href');
            if ((href && !href.startsWith('javascript:') && !sameOrigin(href)) ||
                !sameOrigin(control.getAttribute('formaction') || control.form?.action)) return 'changed';
            if (control.target === '_blank') control.target = '_self';
            if (control.form?.target === '_blank') control.form.target = '_self';
            control.click();
            return 'exported';
        }
    }
    return 'wait';
}
