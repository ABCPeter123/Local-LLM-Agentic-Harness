// The game state is independent of the browser so it can be tested directly.
const MODES = Object.freeze({
  easy: { rows: 9, cols: 9, mines: 10 },
  medium: { rows: 16, cols: 16, mines: 40 },
  hard: { rows: 16, cols: 30, mines: 99 }
});

class Minefield {
  constructor(rows, cols, mineCount, random = Math.random) {
    if (![rows, cols, mineCount].every(Number.isInteger) || rows < 1 || cols < 1 ||
        mineCount < 0 || mineCount >= rows * cols) throw new RangeError('Invalid minefield size');
    this.rows = rows;
    this.cols = cols;
    this.mineCount = mineCount;
    this.random = random;
    this.placed = false;
    this.cells = Array.from({ length: rows * cols }, () => ({
      mine: false, count: 0, revealed: false, flagged: false
    }));
    this.reset();
  }

  neighbors(index) {
    const row = Math.floor(index / this.cols), col = index % this.cols;
    const result = [];
    for (let r = row - 1; r <= row + 1; r++) {
      for (let c = col - 1; c <= col + 1; c++) {
        if (r >= 0 && r < this.rows && c >= 0 && c < this.cols && (r !== row || c !== col)) {
          result.push(r * this.cols + c);
        }
      }
    }
    return result;
  }

  placeMines(first) {
    let excluded = new Set([first, ...this.neighbors(first)]);
    if (this.cells.length - excluded.size < this.mineCount) excluded = new Set([first]);
    const available = this.cells.map((_, i) => i).filter(i => !excluded.has(i));
    for (let i = available.length - 1; i > 0; i--) {
      const j = Math.floor(this.random() * (i + 1));
      [available[i], available[j]] = [available[j], available[i]];
    }
    for (const i of available.slice(0, this.mineCount)) this.cells[i].mine = true;
    for (let i = 0; i < this.cells.length; i++) {
      this.cells[i].count = this.neighbors(i).filter(n => this.cells[n].mine).length;
    }
    this.placed = true;
  }

  reset() {
    // Reset retains the mine layout. A new Minefield creates a new layout.
    for (const cell of this.cells) {
      cell.revealed = false;
      cell.flagged = false;
    }
    this.flags = 0;
    this.revealed = 0;
    this.status = 'ready';
  }

  toggleFlag(index) {
    const cell = this.cells[index];
    if (!cell || cell.revealed || this.status === 'won' || this.status === 'lost') return false;
    if (!cell.flagged && this.flags >= this.mineCount) return false;
    cell.flagged = !cell.flagged;
    this.flags += cell.flagged ? 1 : -1;
    return true;
  }

  reveal(index) {
    const cell = this.cells[index];
    if (!cell || cell.flagged || cell.revealed || this.status === 'won' || this.status === 'lost') return false;
    if (!this.placed) this.placeMines(index);
    this.status = 'playing';
    if (cell.mine) {
      this.status = 'lost';
      return true;
    }
    const queue = [index];
    while (queue.length) {
      const i = queue.pop(), current = this.cells[i];
      if (current.revealed || current.flagged || current.mine) continue;
      current.revealed = true;
      this.revealed++;
      if (current.count === 0) queue.push(...this.neighbors(i));
    }
    if (this.revealed === this.cells.length - this.mineCount) this.status = 'won';
    return true;
  }
}

class MinesweeperUI {
  constructor(doc) {
    this.doc = doc;
    this.board = doc.getElementById('game-board');
    this.difficulty = doc.getElementById('difficulty');
    this.counter = doc.getElementById('mines-left');
    this.timer = doc.getElementById('timer');
    this.message = doc.getElementById('message');
    this.flagButton = doc.getElementById('flag-mode');
    this.interval = null;
    this.started = null;
    this.flagMode = false;
    doc.getElementById('new-game').addEventListener('click', () => this.newGame());
    doc.getElementById('reset-game').addEventListener('click', () => this.reset());
    this.difficulty.addEventListener('change', () => this.newGame());
    this.flagButton.addEventListener('click', () => {
      this.flagMode = !this.flagMode;
      this.flagButton.setAttribute('aria-pressed', String(this.flagMode));
    });
    this.board.addEventListener('click', event => {
      const index = this.cellIndex(event.target);
      if (index !== null) this.act(index, this.flagMode);
    });
    this.board.addEventListener('contextmenu', event => {
      const index = this.cellIndex(event.target);
      if (index === null) return;
      event.preventDefault();
      this.act(index, true);
    });
    this.board.addEventListener('keydown', event => {
      const index = this.cellIndex(event.target);
      if (index === null) return;
      if (event.key.toLowerCase() === 'f') {
        event.preventDefault();
        this.act(index, true);
        return;
      }
      const offsets = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -this.game.cols, ArrowDown: this.game.cols };
      if (!(event.key in offsets)) return;
      const next = index + offsets[event.key];
      if (next < 0 || next >= this.game.cells.length ||
          (event.key === 'ArrowLeft' && index % this.game.cols === 0) ||
          (event.key === 'ArrowRight' && index % this.game.cols === this.game.cols - 1)) return;
      event.preventDefault();
      this.board.children[next].focus();
    });
    this.newGame();
  }

  cellIndex(target) {
    const cell = target.closest('button[data-index]');
    return cell && this.board.contains(cell) ? Number(cell.dataset.index) : null;
  }

  stopTimer() {
    if (this.interval !== null) clearInterval(this.interval);
    this.interval = null;
    this.started = null;
  }

  newGame() {
    const { rows, cols, mines } = MODES[this.difficulty.value] || MODES.easy;
    this.game = new Minefield(rows, cols, mines);
    this.reset();
  }

  reset() {
    this.stopTimer();
    this.game.reset();
    this.flagMode = false;
    this.flagButton.setAttribute('aria-pressed', 'false');
    this.timer.textContent = '0';
    this.board.style.setProperty('--cols', this.game.cols);
    const fragment = this.doc.createDocumentFragment();
    for (let i = 0; i < this.game.cells.length; i++) {
      const button = this.doc.createElement('button');
      button.type = 'button';
      button.dataset.index = String(i);
      fragment.appendChild(button);
    }
    this.board.replaceChildren(fragment);
    this.render();
  }

  act(index, flag) {
    const changed = flag ? this.game.toggleFlag(index) : this.game.reveal(index);
    if (!changed) return;
    if (this.game.status === 'playing' && this.started === null) {
      this.started = Date.now();
      this.interval = setInterval(() => {
        this.timer.textContent = String(Math.floor((Date.now() - this.started) / 1000));
      }, 250);
    }
    if (this.game.status === 'won' || this.game.status === 'lost') this.stopTimer();
    this.render();
  }

  render() {
    this.counter.textContent = String(this.game.mineCount - this.game.flags);
    const status = this.game.status;
    this.message.textContent = status === 'won' ? 'You won!' : status === 'lost' ? 'Game over. Try again!' : '';
    this.message.className = 'message' + (status === 'won' ? ' win' : status === 'lost' ? ' lose' : '');
    for (let i = 0; i < this.game.cells.length; i++) {
      const cell = this.game.cells[i], button = this.board.children[i];
      const showMine = status === 'lost' && cell.mine;
      const wrongFlag = status === 'lost' && cell.flagged && !cell.mine;
      const label = showMine ? 'mine' : wrongFlag ? 'incorrect flag' : cell.flagged ? 'flagged'
        : cell.revealed ? (cell.count ? cell.count + ' adjacent mines' : 'empty') : 'hidden';
      button.className = 'cell' + (cell.revealed ? ' revealed' : '') +
        (cell.flagged ? ' flagged' : '') + (showMine ? ' mine' : '') + (wrongFlag ? ' wrong' : '') +
        (cell.revealed && cell.count ? ' number-' + cell.count : '');
      button.textContent = showMine ? '✹' : wrongFlag ? '×' : cell.flagged ? '⚑'
        : cell.revealed && cell.count ? String(cell.count) : '';
      button.setAttribute('aria-label', 'Row ' + (Math.floor(i / this.game.cols) + 1) +
        ', column ' + (i % this.game.cols + 1) + ', ' + label);
      button.setAttribute('aria-disabled', String(cell.revealed || status === 'won' || status === 'lost'));
    }
  }
}

if (typeof module !== 'undefined' && module.exports) module.exports = { Minefield, MODES };
if (typeof document !== 'undefined') new MinesweeperUI(document);
