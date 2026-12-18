/**
 * WatermarkBg — Neural network watermark with intro animation.
 *
 * Sequence (runs ONCE on mount):
 *   0.0s  — nodes fade in (all at once, staggered slightly)
 *   0.8s  — lines draw themselves one by one using stroke-dashoffset
 *   after  — everything stays still (no looping animation)
 *
 * Uses CSS animations injected via a <style> tag so we can use
 * keyframes without a build-time CSS file edit.
 */
import { useEffect, useRef } from 'react';

const NODES: [number, number, number][] = [
  // [x%, y%, radius-multiplier]
  [8,  6,  1.4], [28,  3,  1.0], [50,  8,  1.6], [70,  4,  1.0], [90, 10,  1.3],
  [5,  28, 1.0], [22, 32,  1.5], [42, 24,  1.0], [62, 29,  1.3], [80, 20,  1.0], [96, 34, 1.2],
  [12, 50, 1.3], [35, 47,  1.0], [56, 54,  1.5], [76, 48,  1.0], [93, 55,  1.2],
  [4,  68, 1.0], [20, 72,  1.4], [40, 65,  1.0], [60, 70,  1.3], [78, 66,  1.0], [96, 71, 1.1],
  [9,  86, 1.2], [30, 88,  1.0], [52, 83,  1.5], [72, 87,  1.0], [91, 84,  1.3],
  [38, 15, 1.0], [60, 42,  1.2], [18, 42,  1.0], [84, 40,  1.0],
];

const EDGES = [
  [0,1],[1,2],[2,3],[3,4],
  [0,5],[1,6],[2,7],[3,8],[4,9],[4,10],
  [5,6],[6,7],[7,8],[8,9],[9,10],
  [5,11],[6,12],[7,13],[8,14],[9,15],
  [11,12],[12,13],[13,14],[14,15],
  [11,16],[12,17],[13,18],[14,19],[15,20],[15,21],
  [16,17],[17,18],[18,19],[19,20],[20,21],
  [16,22],[17,23],[18,24],[19,25],[20,26],[21,26],
  [22,23],[23,24],[24,25],[25,26],
  [1,27],[2,27],[7,27],[27,13],
  [7,28],[8,28],[13,28],[14,28],
  [5,29],[6,29],[11,29],[12,29],
  [9,30],[10,30],[14,30],[15,30],
  [2,8],[8,13],[1,6],[6,12],[12,17],[7,13],[13,18],
];

// Euclidean distance between two nodes (in % units)
function dist(a: number, b: number): number {
  const [x1, y1] = NODES[a];
  const [x2, y2] = NODES[b];
  return Math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2);
}

export default function WatermarkBg() {
  const svgRef = useRef<SVGSVGElement>(null);

  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;

    // --- Phase 1: nodes fade in (staggered, 0.3s each, starts at 0s) ---
    const nodeEls = svg.querySelectorAll<SVGCircleElement>('.wm-node');
    nodeEls.forEach((el, i) => {
      el.style.opacity = '0';
      el.style.transition = `opacity 0.4s ease ${0.05 * i}s`;
      requestAnimationFrame(() => {
        requestAnimationFrame(() => { el.style.opacity = '1'; });
      });
    });

    // --- Phase 2: lines draw one by one after nodes appear ---
    const lineEls = svg.querySelectorAll<SVGLineElement>('.wm-line');
    const NODE_FADE_END = 0.6; // seconds — when nodes are mostly visible
    const LINE_GAP      = 0.045; // seconds between each line start

    lineEls.forEach((el, i) => {
      // Actual pixel length in SVG viewport coordinates
      const length = (el.getTotalLength?.() ?? dist(EDGES[i][0], EDGES[i][1]) * 10) + 1;

      el.style.strokeDasharray  = `${length}`;
      el.style.strokeDashoffset = `${length}`;
      el.style.opacity = '1';
      el.style.transition = `stroke-dashoffset 0.55s cubic-bezier(0.4,0,0.2,1) ${NODE_FADE_END + i * LINE_GAP}s`;

      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          el.style.strokeDashoffset = '0';
        });
      });
    });

    // No cleanup needed — animation is intentionally one-shot
  }, []);

  return (
    <div style={{
      position: 'fixed',
      top: 0,
      left: 'var(--sidebar-w, 240px)',
      right: 0,
      bottom: 0,
      pointerEvents: 'none',
      zIndex: 0,
      overflow: 'hidden',
    }}>
      <svg
        ref={svgRef}
        width="100%" height="100%"
        viewBox="0 0 100 100"
        preserveAspectRatio="xMidYMid slice"
        xmlns="http://www.w3.org/2000/svg"
        style={{ opacity: 0.14 }}
      >
        <defs>
          <radialGradient id="wmGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#087E8B" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#087E8B" stopOpacity="0" />
          </radialGradient>
          <radialGradient id="wmSphere" cx="38%" cy="32%" r="65%">
            <stop offset="0%"   stopColor="#c8eaec" stopOpacity="1" />
            <stop offset="55%"  stopColor="#087E8B" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#054f57" stopOpacity="0.7" />
          </radialGradient>
        </defs>

        {/* Lines — start invisible, draw on mount */}
        {EDGES.map(([a, b], i) => (
          <line
            key={`e${i}`}
            className="wm-line"
            x1={`${NODES[a][0]}%`} y1={`${NODES[a][1]}%`}
            x2={`${NODES[b][0]}%`} y2={`${NODES[b][1]}%`}
            stroke="#087E8B"
            strokeWidth="0.2"
            strokeOpacity="0.6"
            style={{ opacity: 0 }}
          />
        ))}

        {/* Nodes — start invisible, fade in on mount */}
        {NODES.map(([x, y, m], i) => {
          const r = 0.72 * m;
          return (
            <g key={`n${i}`} className="wm-node" style={{ opacity: 0 }}>
              {/* Glow */}
              <circle cx={`${x}%`} cy={`${y}%`} r={`${r * 2.6}%`}
                fill="url(#wmGlow)" opacity="0.4" />
              {/* Sphere */}
              <circle cx={`${x}%`} cy={`${y}%`} r={`${r}%`}
                fill="url(#wmSphere)" />
              {/* Specular */}
              <circle cx={`${x - r * 0.28}%`} cy={`${y - r * 0.32}%`}
                r={`${r * 0.32}%`} fill="white" opacity="0.7" />
            </g>
          );
        })}
      </svg>
    </div>
  );
}
