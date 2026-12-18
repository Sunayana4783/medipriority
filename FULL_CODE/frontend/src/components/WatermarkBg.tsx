/**
 * WatermarkBg — animated SVG neural-network watermark.
 * Nodes gently pulse and "breathe"; lines fade in and out slowly.
 * Opacity raised to 0.13 — visible but non-distracting.
 */
export default function WatermarkBg() {
  const nodes: [number, number, number][] = [
    // [x%, y%, size-multiplier]
    [8,  6,  1.4], [28,  3,  1.0], [50,  8,  1.6], [70,  4,  1.0], [90, 10,  1.3],
    [5,  28, 1.0], [22, 32,  1.5], [42, 24,  1.0], [62, 29,  1.3], [80, 20,  1.0], [96, 34, 1.2],
    [12, 50, 1.3], [35, 47,  1.0], [56, 54,  1.5], [76, 48,  1.0], [93, 55,  1.2],
    [4,  68, 1.0], [20, 72,  1.4], [40, 65,  1.0], [60, 70,  1.3], [78, 66,  1.0], [96, 71, 1.1],
    [9,  86, 1.2], [30, 88,  1.0], [52, 83,  1.5], [72, 87,  1.0], [91, 84,  1.3],
    [38, 15, 1.0], [60, 42,  1.2], [18, 42,  1.0], [84, 40,  1.0],
  ];

  const edges = [
    [0,1],[1,2],[2,3],[3,4],
    [0,5],[1,6],[2,7],[3,8],[4,9],[4,10],
    [5,6],[6,7],[7,8],[8,9],[9,10],
    [5,11],[6,12],[7,13],[8,14],[9,15],
    [11,12],[12,13],[13,14],[14,15],
    [11,16],[12,17],[13,18],[14,19],[15,20],[15,21],
    [16,17],[17,18],[18,19],[19,20],[20,21],
    [16,22],[17,23],[18,24],[19,25],[20,26],[21,26],
    [22,23],[23,24],[24,25],[25,26],
    // cross-links
    [1,27],[2,27],[7,27],[27,13],
    [7,28],[8,28],[13,28],[14,28],
    [5,29],[6,29],[11,29],[12,29],
    [9,30],[10,30],[14,30],[15,30],
    [2,8],[8,13],[1,6],[6,12],[12,17],[7,13],[13,18],
  ];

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
        width="100%" height="100%"
        viewBox="0 0 100 100"
        preserveAspectRatio="xMidYMid slice"
        xmlns="http://www.w3.org/2000/svg"
        style={{ opacity: 0.13 }}
      >
        <defs>
          <radialGradient id="glow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#087E8B" stopOpacity="0.8" />
            <stop offset="100%" stopColor="#087E8B" stopOpacity="0" />
          </radialGradient>
          <radialGradient id="sphere" cx="38%" cy="32%" r="65%">
            <stop offset="0%" stopColor="#c8eaec" stopOpacity="1" />
            <stop offset="55%" stopColor="#087E8B" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#054f57" stopOpacity="0.7" />
          </radialGradient>

          {/* Animate the whole SVG: slow floating */}
          <animateTransform />
        </defs>

        {/* Animated group — slow breathing scale */}
        <g>
          <animateTransform
            attributeName="transform"
            type="scale"
            values="1;1.012;1"
            dur="8s"
            repeatCount="indefinite"
            additive="sum"
            calcMode="spline"
            keySplines="0.4 0 0.6 1; 0.4 0 0.6 1"
          />

          {/* Lines */}
          {edges.map(([a, b], i) => {
            const delay = ((i * 0.4) % 6).toFixed(1);
            return (
              <line key={i}
                x1={`${nodes[a][0]}%`} y1={`${nodes[a][1]}%`}
                x2={`${nodes[b][0]}%`} y2={`${nodes[b][1]}%`}
                stroke="#087E8B"
                strokeWidth="0.18"
                strokeOpacity="0.55"
              >
                <animate
                  attributeName="stroke-opacity"
                  values="0.25;0.65;0.25"
                  dur={`${5 + (i % 4)}s`}
                  begin={`${delay}s`}
                  repeatCount="indefinite"
                  calcMode="spline"
                  keySplines="0.4 0 0.6 1; 0.4 0 0.6 1"
                />
              </line>
            );
          })}

          {/* Nodes */}
          {nodes.map(([x, y, m], i) => {
            const r = 0.7 * m;
            const delay = ((i * 0.3) % 4).toFixed(1);
            const dur = `${4 + (i % 3)}s`;
            return (
              <g key={i}>
                {/* Glow ring — pulses */}
                <circle cx={`${x}%`} cy={`${y}%`} r={`${r * 2.5}%`}
                  fill="url(#glow)">
                  <animate attributeName="r"
                    values={`${r * 1.8}%;${r * 3.2}%;${r * 1.8}%`}
                    dur={dur} begin={`${delay}s`} repeatCount="indefinite"
                    calcMode="spline" keySplines="0.4 0 0.6 1; 0.4 0 0.6 1" />
                  <animate attributeName="opacity"
                    values="0.3;0.7;0.3"
                    dur={dur} begin={`${delay}s`} repeatCount="indefinite"
                    calcMode="spline" keySplines="0.4 0 0.6 1; 0.4 0 0.6 1" />
                </circle>

                {/* Sphere */}
                <circle cx={`${x}%`} cy={`${y}%`} r={`${r}%`}
                  fill="url(#sphere)">
                  <animate attributeName="r"
                    values={`${r}%;${r * 1.18}%;${r}%`}
                    dur={dur} begin={`${delay}s`} repeatCount="indefinite"
                    calcMode="spline" keySplines="0.4 0 0.6 1; 0.4 0 0.6 1" />
                </circle>

                {/* Specular highlight */}
                <circle
                  cx={`${x - r * 0.28}%`} cy={`${y - r * 0.32}%`}
                  r={`${r * 0.32}%`}
                  fill="white" opacity="0.65"
                />
              </g>
            );
          })}
        </g>
      </svg>
    </div>
  );
}
