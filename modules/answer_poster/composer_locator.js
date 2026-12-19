// Read-only, bounded traversal. Each node is visited once, including open
// shadow roots. Never treat a cached class name or a paragraph as an editor.
const mode = arguments[0];
const reference = arguments[1];
const deadline = performance.now() + 150;
const stack = [{node: document.documentElement, composer: null, post: false}];
let visited = 0;
const editors = [], triggers = [], actions = [];
function parent(el) { return el.parentElement || el.getRootNode().host || null; }
function visible(el) {
    return el.isConnected && el.getClientRects().length > 0 &&
        getComputedStyle(el).visibility !== 'hidden';
}
function editable(el) {
    return visible(el) && !el.disabled && !el.readOnly &&
        el.getAttribute('aria-disabled') !== 'true' &&
        (el.isContentEditable || el.tagName === 'TEXTAREA');
}
function isComposer(el) {
    return el.matches('shreddit-comment-composer, shreddit-comment-composer-placeholder, #sticky-comment-composer-wrapper, .commentarea > form');
}
// Submission must belong to the exact composer containing the chosen editor.
let owner = null;
if (mode === 'submit') {
    for (let el = reference, hops = 0; el && hops++ < 80; el = parent(el)) {
        if (isComposer(el)) { owner = el; break; }
    }
    if (!owner) return null;
    stack.splice(0, stack.length, {node: owner, composer: owner, post: false});
}
while (stack.length && visited++ < 16000 && performance.now() < deadline) {
    const {node: el, composer: inherited, post: inPost} = stack.pop();
    if (!el || el.nodeType !== 1) continue;
    // Prune reply composers, navigation, search and unrelated dialogs.
    if (el.matches('shreddit-comment, header, nav, shreddit-search, [role="search"], [role="dialog"]')) continue;
    const composer = isComposer(el) ? el : inherited;
    const post = inPost || el.matches('shreddit-post');
    if (composer && editable(el)) {
        // Use the editable root, not its inherited editable paragraphs.
        if (!el.parentElement || !el.parentElement.isContentEditable) editors.push(el);
    }
    const interactive = el.matches('button, [role="button"], textarea, input');
    if ((composer || post) && interactive && visible(el) && !el.disabled && el.getAttribute('aria-disabled') !== 'true') {
        const label = (el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.textContent || '').trim().toLowerCase();
        if (mode === 'submit' && composer && el.matches('button, [role="button"]') &&
            (el.getAttribute('type') === 'submit' || /^(comment|post|reply)$/.test(label))) return el;
        if (composer && interactive && /join the conversation|add a comment|what are your thoughts/.test(label)) triggers.push(el);
        if (post && interactive && (el.getAttribute('name') === 'comments-action-button' ||
            /^(comment|comments|\d+ comments?)$/.test(label) ||
            /comment/i.test(el.getAttribute('aria-label') || ''))) actions.push(el);
    }
    // Only direct children: no recursive querySelectorAll('*') expansion.
    for (let child = el.lastElementChild; child; child = child.previousElementSibling) {
        stack.push({node: child, composer, post});
    }
    if (el.shadowRoot) {
        for (let child = el.shadowRoot.lastElementChild; child; child = child.previousElementSibling) {
            stack.push({node: child, composer, post});
        }
    }
}
// A partial traversal cannot establish an unambiguous target.
if (stack.length) return null;
if (mode === 'editor') return editors.length === 1 ? editors[0] : null;
if (mode === 'trigger') return triggers[0] || null;
if (mode === 'action') return actions[0] || null;
return null;
