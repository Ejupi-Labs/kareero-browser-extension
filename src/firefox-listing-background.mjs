import { installDelivery } from './listing-delivery-background.mjs';
import { hasFirefoxTransfer } from './firefox-transfer-permission.mjs';

const api = globalThis.browser;
if (api?.runtime?.id === 'listing-inbox@kareero.org') installDelivery(api, hasFirefoxTransfer);
