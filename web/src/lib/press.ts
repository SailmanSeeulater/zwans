/** The compaction divider's numbers: a row of ticks standing for the context as it was, of
 * which the share still standing is the share of it that was kept. */
export const TICKS = 72;

export function pressed(before: number, after: number, ticks = TICKS): { kept: number; lighter: number } {
  if (!(before > 0) || !(after >= 0)) return { kept: ticks, lighter: 0 };
  const share = Math.min(1, after / before);
  // Something is always kept, and once anything went, at least one tick shows it.
  const kept = share >= 1 ? ticks : Math.min(ticks - 1, Math.max(1, Math.round(share * ticks)));
  return { kept, lighter: Math.round((1 - share) * 100) };
}

/** How tall a pressed tick was, 0 to 1: uneven, as a conversation is, and always the same. */
export function wasTall(i: number): number {
  const noise = Math.sin(i * 12.9898) * 43758.5453;
  return 0.35 + 0.65 * (noise - Math.floor(noise));
}
