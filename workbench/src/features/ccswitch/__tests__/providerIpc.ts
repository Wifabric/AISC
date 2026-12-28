import { vi } from "vitest";

export const providerIpc = (rpc: (op: string, args?: object) => Promise<unknown>) => ({
  logUiEvent: vi.fn(async () => undefined), getProviderStatus: vi.fn(), ackSessionExit: vi.fn(async () => ({})),
  ccSwitchTemplates: vi.fn(), pauseSessionInputs: () => () => {},
  ccSwitchProviders: () => rpc("list"),
  ccSwitchSwitch: (_: string, _rt: string, _a: string, target: string) => rpc("switch", { target }),
  ccSwitchRouting: (_: string, _rt: string, _a: string, request: object) => rpc("routing", { request }),
  liveSessionConversations: () => rpc("sessions"),
  conversationPreflight: (_: string, conversation: string) => rpc("preflight", { conversation }),
  conversationRead: (_: string, conversation: string, _a: string, tail: number, before?: number) =>
    rpc("read", { conversation, tail, before }),
  createCodexThread: (_: string, _rt: string, provider: string, context: string, directory?: string) =>
    rpc("create", { provider, context, directory }),
  closeSession: (sid: string) => rpc("close", { sid }),
  openSession: (_: string, sid: string, _a: string, _ws: string, _ch: unknown, conversation: string) =>
    rpc("open", { sid, conversation }),
});
