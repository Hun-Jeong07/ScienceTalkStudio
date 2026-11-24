type TokenProvider = (refresh?: boolean) => Promise<string | null>;
let provider: TokenProvider = async () => null;
export function setTokenProvider(next: TokenProvider) {
  provider = next;
}
export function getToken(refresh = false) {
  return provider(refresh);
}
