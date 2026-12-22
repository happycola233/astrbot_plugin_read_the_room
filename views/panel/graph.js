// The ring of people in the overview and the ribbons between them. Only
// geometry; overview.js draws it.

// Everything is measured in the units of these boxes.
const BOXES = {
  wide: { width: 640, height: 524, radius: 208, picture: 42, arc: 5, broadest: 66, people: 16 },
  narrow: { width: 340, height: 372, radius: 134, picture: 36, arc: 4, broadest: 46, people: 12 },
};
// Between a picture, its arc and the ribbons.
const GAP = 8;
const THINNEST = 1;
// How much of its place an arc may take.
const FULL = 0.86;

// Who sat where the last time, so nobody changes places while one looks.
const seats = new Map();

const angleOf = (index, count) => (index * 2 * Math.PI) / count - Math.PI / 2;
const steps = (one, other, count) => Math.min(Math.abs(one - other), count - Math.abs(one - other));

// Quiet people sit next to those they talk to, busy ones spread over the ring.
// Otherwise all ribbons would hang on one side.
function seat(uids, bonds) {
  const count = uids.length;
  const index = new Map(uids.map((uid, position) => [uid, position]));
  const ties = bonds.map(({ between, weight }) => [...between.map((uid) => index.get(uid)), weight]);
  const total = uids.map((_, one) => ties.reduce((sum, [a, b, weight]) => sum + (a === one || b === one ? weight : 0), 0));
  const busy = total.map((sum) => sum / Math.max(...total));
  const cost = (order) => {
    const at = [];
    for (const [position, one] of order.entries()) at[one] = position;
    let sum = 0;
    for (const [a, b, weight] of ties) {
      sum += ((1 - busy[a]) / total[a] + (1 - busy[b]) / total[b]) * weight * steps(at[a], at[b], count);
    }
    for (const [position, one] of order.entries()) {
      sum += busy[one] * (2 * busy[order[(position + 1) % count]] + busy[order[(position + 2) % count]]);
    }
    return sum;
  };
  let order = uids.map((_, position) => position);
  let least = cost(order);
  // The first one stays at the top; everybody else swaps until nothing gets better.
  for (let better = true; better; ) {
    better = false;
    for (let one = 1; one < count; one += 1) {
      for (let other = one + 1; other < count; other += 1) {
        const swapped = [...order];
        [swapped[one], swapped[other]] = [order[other], order[one]];
        const now = cost(swapped);
        if (now < least - 1e-6) [order, least, better] = [swapped, now, true];
      }
    }
  }
  return order.map((position) => uids[position]);
}

// The people with the strongest ties, the bot at the top.
function choose(bonds, key, people) {
  const ties = new Map();
  for (const { between, weight } of bonds) for (const uid of between) ties.set(uid, (ties.get(uid) || 0) + weight);
  const chosen = [...ties].sort((a, b) => b[1] - a[1]).slice(0, people).map(([uid]) => uid);
  const kept = seats.get(key);
  if (kept?.length === chosen.length && chosen.every((uid) => kept.includes(uid))) return kept;
  const first = chosen.includes("") ? "" : chosen[0];
  const shown = bonds.filter(({ between }) => between.every((uid) => chosen.includes(uid)));
  const order = seat([first, ...chosen.filter((uid) => uid !== first)], shown);
  seats.set(key, order);
  return order;
}

/**
 * Seat the closest people of a chat in a ring and connect them.
 *
 * @param {object[]} bonds Pairs with `between` and `weight`, the closest first.
 * @param {string} key What the picture is of, to find people where they were.
 * @param {boolean} narrow Whether it is for a phone.
 * @returns {object} `width`, `height`, `picture` (a size) and `inner` (the
 *   radius ribbons start at) of the drawing; `people` with `uid`, `x`, `y`,
 *   `side`, `track` and `arc`; `ribbons` with their bond, `path` and `strength`
 *   from 0 to 1.
 */
export function layOut(bonds, key, narrow) {
  const box = BOXES[narrow ? "narrow" : "wide"];
  const { width, height, radius, picture, arc, people } = box;
  const order = choose(bonds, `${key} ${narrow}`, people);
  const count = order.length;
  const seatOf = new Map(order.map((uid, position) => [uid, position]));
  const shown = bonds.filter(({ between }) => between.every((uid) => seatOf.has(uid)));
  const outer = radius - picture / 2 - GAP;
  const inner = outer - arc / 2 - 3;
  const point = (distance, angle) =>
    [width / 2 + distance * Math.cos(angle), height / 2 + distance * Math.sin(angle)].map((value) => value.toFixed(1)).join(" ");
  const along = (distance, from, to) =>
    `A${distance} ${distance} 0 ${to - from > Math.PI ? 1 : 0} 1 ${point(distance, to)}`;

  // Everybody has the same room; how much of it is filled shows their ties.
  const totals = order.map((uid) => shown.reduce((sum, bond) => sum + (bond.between.includes(uid) ? bond.weight : 0), 0));
  const room = (2 * Math.PI * inner * FULL) / count;
  const unit = Math.min(box.broadest, room) / Math.max(...totals);
  const broad = ({ weight }) => Math.max(THINNEST, weight * unit) / inner;

  // Where on somebody's arc a ribbon starts: the one to the right neighbor at the right.
  const ends = new Map(shown.map((bond) => [bond, new Map()]));
  const seated = order.map((uid, position) => {
    const middle = angleOf(position, count);
    const mine = shown
      .filter((bond) => bond.between.includes(uid))
      .map((bond) => ({ bond, turn: (seatOf.get(bond.between.find((one) => one !== uid)) - position + count) % count }))
      .sort((a, b) => b.turn - a.turn);
    const size = mine.reduce((sum, { bond }) => sum + broad(bond), 0);
    let at = middle - size / 2;
    for (const { bond } of mine) {
      ends.get(bond).set(uid, [at, at + broad(bond)]);
      at += broad(bond);
    }
    const [cos, sin] = [Math.cos(middle), Math.sin(middle)];
    const upright = narrow || Math.abs(cos) < 0.2;
    const [half, cap] = [(Math.PI / count) * FULL, arc / 2 / outer];
    const line = (from, to) => `M${point(outer, from)}${along(outer, from, Math.max(to, from + 0.001))}`;
    return {
      uid,
      x: ((width / 2 + radius * cos) / width) * 100,
      y: ((height / 2 + radius * sin) / height) * 100,
      side: upright ? (sin < -0.01 ? "up" : "down") : cos > 0 ? "right" : "left",
      track: line(middle - half + cap, middle + half - cap),
      arc: line(middle - size / 2 + Math.min(cap, size / 2), middle + size / 2 - Math.min(cap, size / 2)),
    };
  });

  // A curve that leaves the ring straight inwards, the deeper the farther it goes.
  const curve = (from, to) => {
    const apart = Math.abs(Math.sin((to - from) / 2));
    const depth = inner * (1 - 0.96 * apart ** 0.75);
    return `C${point(depth, from)} ${point(depth, to)} ${point(inner, to)}`;
  };
  const most = shown[0]?.weight || 1;
  const ribbons = shown.map((bond) => {
    const [[a, b], [c, d]] = bond.between.map((uid) => ends.get(bond).get(uid));
    const path = `M${point(inner, a)}${along(inner, a, b)}${curve(b, c)}${along(inner, c, d)}${curve(d, a)}Z`;
    return { ...bond, path, strength: Math.sqrt(bond.weight / most) };
  });
  return { width, height, picture, inner, people: seated, ribbons };
}
