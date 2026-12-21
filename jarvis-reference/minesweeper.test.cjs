const test = require('node:test');
const assert = require('node:assert/strict');
const { Minefield, MODES } = require('./minesweeper.js');

function seeded(seed) {
  return () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
}

test('all difficulty layouts have correct rectangular neighbors and mine counts', () => {
  for (const { rows, cols, mines } of Object.values(MODES)) {
    for (let seed = 1; seed <= 8; seed++) {
      const game = new Minefield(rows, cols, mines, seeded(seed));
      const first = Math.floor(rows * cols / 2);
      assert.equal(game.cells.length, rows * cols);
      assert.equal(game.neighbors(0).length, 3);
      assert.equal(game.neighbors(cols - 1).length, 3);
      assert.equal(game.neighbors(rows * cols - 1).length, 3);
      game.reveal(first);
      assert.equal(game.cells.filter(c => c.mine).length, mines);
      assert.equal(game.cells[first].mine, false);
      assert.equal(game.cells[first].count, 0);
      game.cells.forEach((cell, i) => {
        const adjacent = game.neighbors(i);
        assert.equal(cell.count, adjacent.filter(n => game.cells[n].mine).length);
        for (const n of adjacent) assert.ok(game.neighbors(n).includes(i));
      });
    }
  }
});

test('flags, flood fill, win, reset and loss work', () => {
  const game = new Minefield(9, 9, 10, seeded(42));
  assert.equal(game.toggleFlag(0), true);
  assert.equal(game.reveal(0), false);
  game.toggleFlag(0);
  game.reveal(0);
  assert.ok(game.revealed > 1);
  const mines = game.cells.map(c => c.mine);
  const mine = mines.indexOf(true);
  game.toggleFlag(mine);
  assert.equal(game.flags, 1);
  game.reset();
  assert.deepEqual(game.cells.map(c => c.mine), mines);
  assert.equal(game.flags, 0);
  assert.equal(game.revealed, 0);
  game.reveal(mine);
  assert.equal(game.status, 'lost');
  assert.equal(game.toggleFlag(0), false);
  game.reset();
  game.cells.forEach((c, i) => { if (!c.mine) game.reveal(i); });
  assert.equal(game.status, 'won');
  assert.equal(game.revealed, 71);
  assert.equal(game.reveal(mine), false);
});

test('dense small boards keep the first cell safe', () => {
  const game = new Minefield(2, 2, 3, seeded(1));
  game.reveal(0);
  assert.equal(game.cells[0].mine, false);
  assert.equal(game.status, 'won');
  assert.throws(() => new Minefield(1, 1, 1), RangeError);
});
