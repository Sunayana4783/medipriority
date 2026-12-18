/**
 * WatermarkBg — inline SVG neural-network pattern rendered as a fixed
 * background watermark behind the main content area.
 * Mimics the connected-spheres/nodes image provided by the user.
 * Opacity kept very low (0.055) so it's visible but never distracting.
 */
export default function WatermarkBg() {
  // Node positions (x%, y%) — spread across the viewport
  const nodes = [
    [12, 8], [30, 5], [52, 12], [72, 7], [88, 14],
    [8, 28], [25, 33], [45, 25], [65, 30], [82, 22], [95, 35],
    [15, 50], [38, 48], [58, 55], [78, 50], [92, 58],
    [5, 68], [22, 72], [42, 65], [62, 70], [80, 68], [97, 72],
    [10, 85], [32, 88], [55, 82], [74, 88], [90, 85],
  ];

  // Connections between node indices
  const edges = [
    [0,1],[1,2],[2,3],[3,4],
    [0,5],[1,6],[2,7],[3,8],[4,9],
    [5,6],[6,7],[7,8],[8,9],[9,10],
    [5,11],[6,12],[7,13],[8,14],[9,15],
    [11,12],[12,13],[13,14],[14,15],[15,16],
    [11,17],[12,18],[13,19],[14,20],[15,21],
    [17,18],[18,19],[19,20],[20,21],
    [17,22],[18,23],[19,24],[20,25],[21,26],
    [22,23],[23,24],[24,25],[25,26],
    [2,12],[7,19],[3,8],[6,13],[8,20],
    [1,7],[9,14],[10,15],[4,10],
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
        width="100%"
        height="100%"
        viewBox="0 0 100 100"
        preserveAspectRatio="xMidYMid slice"
        xmlns="http://www.w3.org/2000/svg"
        style={{ opacity: 0.055 }}
      >
        <defs>
          {/* Radial glow for nodes */}
          <radialGradient id="nodeGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#087E8B" stopOpacity="1" />
            <stop offset="100%" stopColor="#087E8B" stopOpacity="0" />
          </radialGradient>
          <radialGradient id="nodeSphere" cx="40%" cy="35%" r="60%">
            <stop offset="0%" stopColor="#c8e8ea" stopOpacity="1" />
            <stop offset="60%" stopColor="#087E8B" stopOpacity="0.8" />
            <stop offset="100%" stopColor="#065f6a" stopOpacity="0.6" />
          </radialGradient>
        </defs>

        {/* Connection lines */}
        {edges.map(([a, b], i) => (
          <line
            key={i}
            x1={`${nodes[a][0]}%`} y1={`${nodes[a][1]}%`}
            x2={`${nodes[b][0]}%`} y2={`${nodes[b][1]}%`}
            stroke="#087E8B"
            strokeWidth="0.15"
            strokeOpacity="0.5"
          />
        ))}

        {/* Nodes — sphere-like circles with gradient */}
        {nodes.map(([x, y], i) => {
          const r = i % 4 === 0 ? 1.2 : i % 3 === 0 ? 0.9 : 0.65;
          return (
            <g key={i}>
              {/* outer glow */}
              <circle cx={`${x}%`} cy={`${y}%`} r={`${r * 2.2}%`}
                fill="url(#nodeGlow)" opacity="0.3" />
              {/* sphere body */}
              <circle cx={`${x}%`} cy={`${y}%`} r={`${r}%`}
                fill="url(#nodeSphere)" />
              {/* specular highlight */}
              <circle cx={`${x - r * 0.25}%`} cy={`${y - r * 0.3}%`}
                r={`${r * 0.3}%`} fill="white" opacity="0.6" />
            </g>
          );
        })}
      </svg>
    </div>
  );
}
