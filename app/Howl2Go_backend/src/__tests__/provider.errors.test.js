import { test, expect, jest, beforeEach, afterEach } from '@jest/globals';
import { APIError, APIConnectionError, APIConnectionTimeoutError } from 'groq-sdk/error.mjs';
import { llmService, ProviderUnavailableError } from '../services/llm.service.js';

let saved;
beforeEach(() => {
    saved = { client: llmService.client, initialized: llmService.initialized };
    llmService.initialized = true;
    jest.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => Object.assign(llmService, saved));

function rejectWith(error) {
    llmService.client = { chat: { completions: { create: async () => { throw error; } } } };
}

test.each([429, 500, 502, 503, 504, 599])('typed upstream %i is classified as temporary unavailability', async status => {
    const upstream = new APIError(status, { message: 'private-provider-detail' }, '', { secret: 'private-header' });
    rejectWith(upstream);
    await expect(llmService.parseQuery('healthy lunch')).rejects.toMatchObject({ name: 'ProviderUnavailableError', cause: upstream });
    expect(console.error.mock.calls.flat().join(' ')).not.toContain('private-');
});

test.each([new APIConnectionError({ message: 'private-network-detail' }), new APIConnectionTimeoutError({})])('SDK connection/timeout errors retain a safe classification', async error => {
    rejectWith(error);
    await expect(llmService.parseQuery('healthy lunch')).rejects.toBeInstanceOf(ProviderUnavailableError);
});

test.each([new APIError(401, {}, '', {}), new APIError(403, {}, '', {}),
    new TypeError('internal failure'), Object.assign(new Error('untrusted status'), { status: 503 })])(
    'configuration/internal errors are not relabelled as outages', async error => {
        rejectWith(error);
        try { await llmService.parseQuery('healthy lunch'); throw new Error('expected rejection'); }
        catch (caught) { expect(caught).not.toBeInstanceOf(ProviderUnavailableError); expect(caught.cause).toBe(error); }
    });
