// Entry for the virtual screen reader browser bundle: esbuild wraps this and everything it imports in one script that the
// scanner injects into the page it is auditing. The reader is window.__a11yVirtual. The accessible-name function is the very one
// the reader uses to speak a name, so a name we record is the name that was spoken.
import { virtual } from "@guidepup/virtual-screen-reader/browser.js";
import { computeAccessibleName } from "dom-accessibility-api";

window.__a11yVirtual = virtual;
window.__a11yName = computeAccessibleName;
