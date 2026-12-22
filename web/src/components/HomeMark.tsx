"use client";

import { useState, type CSSProperties } from "react";

const Z =
  "M286.530 798.720V788.290L588.020 242.660H422.940Q394.270 242.660 376.460 255.690Q358.650 268.720 344.750 293.920L304.780 364.300H296.090L302.170 225.280H727.040V235.710L425.550 781.340H614.960Q643.630 781.340 660.570 767.880Q677.520 754.410 691.420 729.210L728.780 659.700H737.470L731.380 798.720Z";
const FULL = 90; // characters of a task that fill the mark

/**
 * The Z over an empty session. It's drawn as the page opens, fills with ink from the foot as
 * you write the task, and takes a press. Decoration only: everything it says is said elsewhere.
 */
export function HomeMark({ written }: { written: number }) {
  const [presses, setPresses] = useState(0);
  return (
    <div className="home-mark" style={{ "--ink": Math.min(1, written / FULL) } as CSSProperties} onPointerDown={() => setPresses((n) => n + 1)} aria-hidden="true">
      {presses > 0 && <span key={presses} className="home-mark-ring" />}
      <svg key={`z${presses}`} data-pressed={presses > 0 || undefined} viewBox="280 219 464 586">
        <path className="home-mark-line" d={Z} pathLength={100} />
        <path className="home-mark-body" d={Z} />
        <path className="home-mark-ink" d={Z} />
      </svg>
    </div>
  );
}
