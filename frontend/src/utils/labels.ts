/** Turn a machine token into a short human-readable label without losing the source value. */
export function humanizeToken(token: string): string {
  const words = token.replaceAll("_", " ");
  return words.length === 0 ? words : `${words[0]?.toUpperCase() ?? ""}${words.slice(1)}`;
}
