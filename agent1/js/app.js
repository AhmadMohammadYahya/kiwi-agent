/**
 * Sudoku Game Application Logic & Controller
 */
(function () {
  'use strict';

  const STORAGE_KEY = 'sudoku_active_game_state_v1';
  const STATS_KEY = 'sudoku_player_stats_v1';
  const SETTINGS_KEY = 'sudoku_player_settings_v1';

  class SudokuApp {
    constructor() {
      this.sound = new window.SoundEffects();
      this.confetti = new window.ConfettiCelebration();

      // Settings
      this.settings = this.loadSettings();

      // Game state
      this.difficulty = 'medium';
      this.initialBoard = null;
      this.currentBoard = null;
      this.solution = null;
      this.notes = null; // 9x9 Array of Sets
      this.selectedCell = null; // { r, c }
      this.isNoteMode = false;
      this.mistakes = 0;
      this.hintsUsed = 0;
      this.timerSeconds = 0;
      this.timerInterval = null;
      this.isPaused = false;
      this.isWon = false;
      this.isGameOver = false;
      this.undoStack = [];
      this.redoStack = [];

      this.cacheDom();
      this.bindEvents();
      this.applyTheme(this.settings.theme || 'auto');
      this.updateAudioButtonState();

      // Restore existing game or start new
      if (!this.restoreGameState()) {
        this.startNewGame(this.difficulty, false);
      } else {
        this.renderBoard();
        this.updateStatsBar();
        this.updateNumberPadCounts();
        this.startTimer();
      }
    }

    loadSettings() {
      const defaults = {
        theme: 'auto', // 'auto', 'light', 'dark'
        mistakeLimit: true,
        autoClearNotes: true,
        highlightDuplicates: true,
        highlightRelated: true
      };
      try {
        const stored = localStorage.getItem(SETTINGS_KEY);
        return stored ? { ...defaults, ...JSON.parse(stored) } : defaults;
      } catch (e) {
        return defaults;
      }
    }

    saveSettings() {
      try {
        localStorage.setItem(SETTINGS_KEY, JSON.stringify(this.settings));
      } catch (e) {}
    }

    loadPlayerStats() {
      const defaults = {
        easy: { played: 0, won: 0, bestTime: null },
        medium: { played: 0, won: 0, bestTime: null },
        hard: { played: 0, won: 0, bestTime: null },
        expert: { played: 0, won: 0, bestTime: null }
      };
      try {
        const stored = localStorage.getItem(STATS_KEY);
        return stored ? { ...defaults, ...JSON.parse(stored) } : defaults;
      } catch (e) {
        return defaults;
      }
    }

    savePlayerStats(stats) {
      try {
        localStorage.setItem(STATS_KEY, JSON.stringify(stats));
      } catch (e) {}
    }

    cacheDom() {
      this.boardElem = document.getElementById('sudoku-board');
      this.timerElem = document.getElementById('timer-display');
      this.btnPause = document.getElementById('btn-pause');
      this.mistakesElem = document.getElementById('mistakes-display');
      this.difficultySelect = document.getElementById('difficulty-select');
      this.btnNewGame = document.getElementById('btn-new-game');
      this.btnRestart = document.getElementById('btn-restart');
      this.btnThemeToggle = document.getElementById('btn-theme-toggle');
      this.btnAudioToggle = document.getElementById('btn-audio-toggle');
      this.btnStats = document.getElementById('btn-stats');

      // Action controls
      this.btnUndo = document.getElementById('btn-undo');
      this.btnRedo = document.getElementById('btn-redo');
      this.btnErase = document.getElementById('btn-erase');
      this.btnNotes = document.getElementById('btn-notes');
      this.notesBadge = document.getElementById('notes-badge');
      this.btnHint = document.getElementById('btn-hint');
      this.hintsCountElem = document.getElementById('hints-count');

      // Keypad
      this.numberButtons = document.querySelectorAll('.num-btn');

      // Modals
      this.winModal = document.getElementById('modal-win');
      this.gameOverModal = document.getElementById('modal-game-over');
      this.statsModal = document.getElementById('modal-stats');
      this.pauseOverlay = document.getElementById('pause-overlay');
      this.confirmModal = document.getElementById('modal-confirm');
    }

    bindEvents() {
      // Difficulty change
      this.difficultySelect.addEventListener('change', (e) => {
        this.confirmNewGame(e.target.value);
      });

      // New Game & Restart
      this.btnNewGame.addEventListener('click', () => {
        this.confirmNewGame(this.difficulty);
      });
      this.btnRestart.addEventListener('click', () => {
        this.restartCurrentGame();
      });

      // Timer Pause/Resume
      this.btnPause.addEventListener('click', () => this.togglePause());
      const resumeGame = (e) => {
        if (e) {
          e.preventDefault();
          e.stopPropagation();
        }
        this.togglePause(false);
      };
      this.pauseOverlay.addEventListener('click', resumeGame);
      this.pauseOverlay.addEventListener('touchend', resumeGame);

      // Theme toggle
      this.btnThemeToggle.addEventListener('click', () => this.cycleTheme());

      // Audio toggle
      this.btnAudioToggle.addEventListener('click', () => {
        const isMuted = this.sound.toggleMute();
        this.updateAudioButtonState();
      });

      // Action controls
      this.btnUndo.addEventListener('click', () => this.undo());
      this.btnRedo.addEventListener('click', () => this.redo());
      this.btnErase.addEventListener('click', () => this.eraseSelected());
      this.btnNotes.addEventListener('click', () => this.toggleNoteMode());
      this.btnHint.addEventListener('click', () => this.useHint());

      // Number pad
      this.numberButtons.forEach(btn => {
        btn.addEventListener('click', (e) => {
          const num = parseInt(btn.dataset.num, 10);
          if (num >= 1 && num <= 9) {
            this.handleNumberInput(num);
          }
        });
      });

      // Board click via delegation
      this.boardElem.addEventListener('click', (e) => {
        const cell = e.target.closest('.cell');
        if (!cell) return;
        const r = parseInt(cell.dataset.row, 10);
        const c = parseInt(cell.dataset.col, 10);
        this.selectCell(r, c);
      });

      // Keyboard bindings
      window.addEventListener('keydown', (e) => this.handleKeyDown(e));

      // Stats modal
      this.btnStats.addEventListener('click', () => this.openStatsModal());

      // Modal close handlers
      document.querySelectorAll('.modal-close').forEach(btn => {
        btn.addEventListener('click', (e) => {
          const modal = e.target.closest('.modal-backdrop');
          if (modal) modal.classList.add('hidden');
        });
      });

      // Play Again button in Win Modal
      document.getElementById('btn-play-again')?.addEventListener('click', () => {
        this.winModal.classList.add('hidden');
        this.startNewGame(this.difficulty, true);
      });

      // Try Again button in Game Over Modal
      document.getElementById('btn-game-over-retry')?.addEventListener('click', () => {
        this.gameOverModal.classList.add('hidden');
        this.restartCurrentGame();
      });

      // Continue free-play in Game Over Modal
      document.getElementById('btn-game-over-continue')?.addEventListener('click', () => {
        this.gameOverModal.classList.add('hidden');
        this.isGameOver = false;
        this.startTimer();
      });

      // Confirmation modal buttons
      document.getElementById('btn-confirm-yes')?.addEventListener('click', () => {
        this.confirmModal.classList.add('hidden');
        const nextDiff = this.confirmModal.dataset.nextDiff || this.difficulty;
        this.startNewGame(nextDiff, true);
      });
      document.getElementById('btn-confirm-no')?.addEventListener('click', () => {
        this.confirmModal.classList.add('hidden');
        this.difficultySelect.value = this.difficulty;
      });

      // Save on unload
      window.addEventListener('beforeunload', () => {
        if (!this.isWon) {
          this.saveGameState();
        }
      });
    }

    startNewGame(difficulty = 'medium', isExplicit = true) {
      this.difficulty = difficulty;
      this.difficultySelect.value = difficulty;

      const puzzleData = window.SudokuEngine.generate(difficulty);
      this.initialBoard = puzzleData.initialBoard;
      this.currentBoard = puzzleData.currentBoard;
      this.solution = puzzleData.solution;

      // Initialize empty sets for notes in all 81 cells
      this.notes = Array.from({ length: 9 }, () =>
        Array.from({ length: 9 }, () => new Set())
      );

      this.selectedCell = null;
      this.isNoteMode = false;
      this.mistakes = 0;
      this.hintsUsed = 0;
      this.timerSeconds = 0;
      this.isPaused = false;
      this.isWon = false;
      this.isGameOver = false;
      this.undoStack = [];
      this.redoStack = [];

      this.updateNotesBadge();
      this.renderBoard();
      this.togglePause(false);
      this.updateStatsBar();
      this.updateNumberPadCounts();
      this.updateUndoRedoButtons();
      this.startTimer();
      this.saveGameState();

      // Record games started
      const stats = this.loadPlayerStats();
      stats[this.difficulty].played++;
      this.savePlayerStats(stats);
    }

    restartCurrentGame() {
      this.currentBoard = window.SudokuEngine.copyGrid(this.initialBoard);
      this.notes = Array.from({ length: 9 }, () =>
        Array.from({ length: 9 }, () => new Set())
      );
      this.mistakes = 0;
      this.hintsUsed = 0;
      this.timerSeconds = 0;
      this.isPaused = false;
      this.isWon = false;
      this.isGameOver = false;
      this.undoStack = [];
      this.redoStack = [];

      this.renderBoard();
      this.togglePause(false);
      this.updateStatsBar();
      this.updateNumberPadCounts();
      this.updateUndoRedoButtons();
      this.startTimer();
      this.saveGameState();
    }

    confirmNewGame(nextDifficulty) {
      if (this.isWon || this.isGameOver || this.isBoardEmpty()) {
        this.startNewGame(nextDifficulty, true);
        return;
      }
      this.confirmModal.dataset.nextDiff = nextDifficulty;
      this.confirmModal.classList.remove('hidden');
    }

    isBoardEmpty() {
      if (!this.currentBoard || !this.initialBoard) return true;
      for (let r = 0; r < 9; r++) {
        for (let c = 0; c < 9; c++) {
          if (this.initialBoard[r][c] === 0 && this.currentBoard[r][c] !== 0) {
            return false;
          }
        }
      }
      return true;
    }

    selectCell(r, c) {
      if (this.isPaused || this.isWon || this.isGameOver) return;
      this.selectedCell = { r, c };
      this.updateHighlights();
    }

    handleKeyDown(e) {
      // Do nothing if active in an input/select
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) return;

      // Close modals on Escape
      if (e.key === 'Escape') {
        document.querySelectorAll('.modal-backdrop:not(.hidden)').forEach(m => {
          if (m.id !== 'pause-overlay') m.classList.add('hidden');
        });
        if (this.selectedCell) {
          this.selectedCell = null;
          this.updateHighlights();
        }
        return;
      }

      // If paused, pressing P, Space, Enter, or Escape resumes
      if (this.isPaused) {
        if (e.key === 'p' || e.key === 'P' || e.key === ' ' || e.key === 'Spacebar' || e.key === 'Enter' || e.key === 'Escape') {
          e.preventDefault();
          this.togglePause(false);
        }
        return;
      }

      // Pause toggle on 'p' or Pause key
      if (e.key === 'p' || e.key === 'P') {
        if (!e.ctrlKey && !e.metaKey) {
          this.togglePause();
          return;
        }
      }

      if (this.isWon || this.isGameOver) return;

      // Undo / Redo keyboard shortcuts
      if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z')) {
        e.preventDefault();
        if (e.shiftKey) {
          this.redo();
        } else {
          this.undo();
        }
        return;
      }
      if ((e.ctrlKey || e.metaKey) && (e.key === 'y' || e.key === 'Y')) {
        e.preventDefault();
        this.redo();
        return;
      }

      // Note toggle shortcut: 'n' or 'N'
      if (e.key === 'n' || e.key === 'N') {
        e.preventDefault();
        this.toggleNoteMode();
        return;
      }

      // Hint shortcut: 'h' or 'H'
      if (e.key === 'h' || e.key === 'H') {
        e.preventDefault();
        this.useHint();
        return;
      }

      // Arrow navigation
      const navKeys = {
        ArrowUp: [-1, 0],
        ArrowDown: [1, 0],
        ArrowLeft: [0, -1],
        ArrowRight: [0, 1],
        w: [-1, 0],
        s: [1, 0],
        a: [0, -1],
        d: [0, 1],
        W: [-1, 0],
        S: [1, 0],
        A: [0, -1],
        D: [0, 1]
      };

      if (navKeys[e.key]) {
        e.preventDefault();
        if (!this.selectedCell) {
          this.selectCell(0, 0);
          return;
        }
        const [dr, dc] = navKeys[e.key];
        const newR = Math.max(0, Math.min(8, this.selectedCell.r + dr));
        const newC = Math.max(0, Math.min(8, this.selectedCell.c + dc));
        this.selectCell(newR, newC);
        return;
      }

      // Digit inputs 1-9
      if (e.key >= '1' && e.key <= '9') {
        e.preventDefault();
        this.handleNumberInput(parseInt(e.key, 10));
        return;
      }

      // Erase on Backspace or Delete
      if (e.key === 'Backspace' || e.key === 'Delete' || e.key === '0') {
        e.preventDefault();
        this.eraseSelected();
        return;
      }
    }

    handleNumberInput(num) {
      if (!this.selectedCell) return;
      const { r, c } = this.selectedCell;

      // Given clues cannot be modified
      if (this.initialBoard[r][c] !== 0) return;

      if (this.isNoteMode) {
        this.toggleNote(r, c, num);
      } else {
        this.placeDigit(r, c, num);
      }
    }

    placeDigit(r, c, num) {
      const prevVal = this.currentBoard[r][c];
      const prevNotes = new Set(this.notes[r][c]);

      // If already same number, erase it
      if (prevVal === num) {
        this.eraseSelected();
        return;
      }

      // Record move for undo
      const action = {
        type: 'place',
        r,
        c,
        prevVal,
        newVal: num,
        prevNotes,
        newNotes: new Set(),
        clearedPeersNotes: []
      };

      this.currentBoard[r][c] = num;
      this.notes[r][c].clear();

      // Check if move is wrong according to solution
      const isMistake = this.solution && this.solution[r][c] !== num;

      if (isMistake) {
        this.mistakes++;
        this.sound.playError();
        this.updateStatsBar();

        if (this.settings.mistakeLimit && this.mistakes >= 3) {
          this.renderCell(r, c);
          this.updateHighlights();
          this.triggerGameOver();
          return;
        }
      } else {
        this.sound.playPlace(num);

        // Quality of life: Auto-clear this number from peer notes
        if (this.settings.autoClearNotes) {
          action.clearedPeersNotes = this.clearNotesFromPeers(r, c, num);
        }
      }

      this.undoStack.push(action);
      this.redoStack = []; // Reset redo
      this.updateUndoRedoButtons();

      this.renderCell(r, c);
      this.updateHighlights();
      this.updateNumberPadCounts();
      this.saveGameState();

      this.checkCompletion();
    }

    toggleNote(r, c, num) {
      // Notes can only be added to empty cells
      if (this.currentBoard[r][c] !== 0) return;

      const cellNotes = this.notes[r][c];
      const hadNote = cellNotes.has(num);

      if (hadNote) {
        cellNotes.delete(num);
      } else {
        cellNotes.add(num);
      }

      this.sound.playNote();

      this.undoStack.push({
        type: 'note',
        r,
        c,
        num,
        added: !hadNote
      });
      this.redoStack = [];
      this.updateUndoRedoButtons();

      this.renderCell(r, c);
      this.saveGameState();
    }

    eraseSelected() {
      if (!this.selectedCell) return;
      const { r, c } = this.selectedCell;
      if (this.initialBoard[r][c] !== 0) return;

      const prevVal = this.currentBoard[r][c];
      const prevNotes = new Set(this.notes[r][c]);

      if (prevVal === 0 && prevNotes.size === 0) return;

      this.currentBoard[r][c] = 0;
      this.notes[r][c].clear();

      this.sound.playErase();

      this.undoStack.push({
        type: 'erase',
        r,
        c,
        prevVal,
        prevNotes
      });
      this.redoStack = [];
      this.updateUndoRedoButtons();

      this.renderCell(r, c);
      this.updateHighlights();
      this.updateNumberPadCounts();
      this.saveGameState();
    }

    useHint() {
      if (this.isPaused || this.isWon || this.isGameOver) return;

      let targetR = null;
      let targetC = null;

      // If user has an empty or wrong cell selected, use that
      if (this.selectedCell) {
        const { r, c } = this.selectedCell;
        if (this.initialBoard[r][c] === 0 && this.currentBoard[r][c] !== this.solution[r][c]) {
          targetR = r;
          targetC = c;
        }
      }

      // Otherwise find the first empty/wrong cell
      if (targetR === null) {
        for (let r = 0; r < 9; r++) {
          for (let c = 0; c < 9; c++) {
            if (this.initialBoard[r][c] === 0 && this.currentBoard[r][c] !== this.solution[r][c]) {
              targetR = r;
              targetC = c;
              break;
            }
          }
          if (targetR !== null) break;
        }
      }

      if (targetR === null) return; // All solved!

      const correctVal = this.solution[targetR][targetC];
      const prevVal = this.currentBoard[targetR][targetC];
      const prevNotes = new Set(this.notes[targetR][targetC]);

      this.hintsUsed++;
      this.hintsCountElem.textContent = this.hintsUsed;

      this.currentBoard[targetR][targetC] = correctVal;
      this.notes[targetR][targetC].clear();

      const clearedPeersNotes = this.settings.autoClearNotes
        ? this.clearNotesFromPeers(targetR, targetC, correctVal)
        : [];

      this.undoStack.push({
        type: 'hint',
        r: targetR,
        c: targetC,
        prevVal,
        newVal: correctVal,
        prevNotes,
        clearedPeersNotes
      });
      this.redoStack = [];
      this.updateUndoRedoButtons();

      this.selectCell(targetR, targetC);
      this.sound.playPlace(correctVal);

      // Flash hint animation on the cell
      const cellElem = this.getCellElement(targetR, targetC);
      if (cellElem) {
        cellElem.classList.add('cell-hinted');
        setTimeout(() => cellElem.classList.remove('cell-hinted'), 1200);
      }

      this.renderCell(targetR, targetC);
      this.updateHighlights();
      this.updateNumberPadCounts();
      this.saveGameState();

      this.checkCompletion();
    }

    clearNotesFromPeers(r, c, num) {
      const cleared = [];
      // Row and Column
      for (let i = 0; i < 9; i++) {
        if (i !== c && this.notes[r][i].has(num)) {
          this.notes[r][i].delete(num);
          cleared.push({ r, c: i, num });
          this.renderCell(r, i);
        }
        if (i !== r && this.notes[i][c].has(num)) {
          this.notes[i][c].delete(num);
          cleared.push({ r: i, c, num });
          this.renderCell(i, c);
        }
      }
      // 3x3 Box
      const boxR = Math.floor(r / 3) * 3;
      const boxC = Math.floor(c / 3) * 3;
      for (let br = 0; br < 3; br++) {
        for (let bc = 0; bc < 3; bc++) {
          const currR = boxR + br;
          const currC = boxC + bc;
          if ((currR !== r || currC !== c) && this.notes[currR][currC].has(num)) {
            this.notes[currR][currC].delete(num);
            cleared.push({ r: currR, c: currC, num });
            this.renderCell(currR, currC);
          }
        }
      }
      return cleared;
    }

    undo() {
      if (this.undoStack.length === 0 || this.isPaused || this.isWon || this.isGameOver) return;

      const action = this.undoStack.pop();
      this.redoStack.push(action);
      this.updateUndoRedoButtons();

      if (action.type === 'place' || action.type === 'hint') {
        this.currentBoard[action.r][action.c] = action.prevVal;
        this.notes[action.r][action.c] = new Set(action.prevNotes);

        // Restore cleared peer notes
        if (action.clearedPeersNotes) {
          action.clearedPeersNotes.forEach(entry => {
            this.notes[entry.r][entry.c].add(entry.num);
            this.renderCell(entry.r, entry.c);
          });
        }
        this.renderCell(action.r, action.c);
        this.selectCell(action.r, action.c);
      } else if (action.type === 'erase') {
        this.currentBoard[action.r][action.c] = action.prevVal;
        this.notes[action.r][action.c] = new Set(action.prevNotes);
        this.renderCell(action.r, action.c);
        this.selectCell(action.r, action.c);
      } else if (action.type === 'note') {
        if (action.added) {
          this.notes[action.r][action.c].delete(action.num);
        } else {
          this.notes[action.r][action.c].add(action.num);
        }
        this.renderCell(action.r, action.c);
        this.selectCell(action.r, action.c);
      }

      this.updateHighlights();
      this.updateNumberPadCounts();
      this.saveGameState();
    }

    redo() {
      if (this.redoStack.length === 0 || this.isPaused || this.isWon || this.isGameOver) return;

      const action = this.redoStack.pop();
      this.undoStack.push(action);
      this.updateUndoRedoButtons();

      if (action.type === 'place' || action.type === 'hint') {
        this.currentBoard[action.r][action.c] = action.newVal;
        this.notes[action.r][action.c].clear();

        if (action.clearedPeersNotes) {
          action.clearedPeersNotes.forEach(entry => {
            this.notes[entry.r][entry.c].delete(entry.num);
            this.renderCell(entry.r, entry.c);
          });
        }
        this.renderCell(action.r, action.c);
        this.selectCell(action.r, action.c);
      } else if (action.type === 'erase') {
        this.currentBoard[action.r][action.c] = 0;
        this.notes[action.r][action.c].clear();
        this.renderCell(action.r, action.c);
        this.selectCell(action.r, action.c);
      } else if (action.type === 'note') {
        if (action.added) {
          this.notes[action.r][action.c].add(action.num);
        } else {
          this.notes[action.r][action.c].delete(action.num);
        }
        this.renderCell(action.r, action.c);
        this.selectCell(action.r, action.c);
      }

      this.updateHighlights();
      this.updateNumberPadCounts();
      this.saveGameState();
    }

    updateUndoRedoButtons() {
      this.btnUndo.disabled = this.undoStack.length === 0;
      this.btnRedo.disabled = this.redoStack.length === 0;
    }

    toggleNoteMode() {
      this.isNoteMode = !this.isNoteMode;
      this.updateNotesBadge();
    }

    updateNotesBadge() {
      if (this.isNoteMode) {
        this.btnNotes.classList.add('active');
        this.notesBadge.textContent = 'ON';
        this.notesBadge.classList.add('badge-on');
      } else {
        this.btnNotes.classList.remove('active');
        this.notesBadge.textContent = 'OFF';
        this.notesBadge.classList.remove('badge-on');
      }
    }

    checkCompletion() {
      if (window.SudokuEngine.isCompleteAndValid(this.currentBoard, this.solution)) {
        this.triggerWin();
      }
    }

    triggerWin() {
      this.isWon = true;
      this.stopTimer();
      this.sound.playVictory();
      this.confetti.start(4500);

      // Record victory in stats
      const stats = this.loadPlayerStats();
      const diffStat = stats[this.difficulty];
      diffStat.won++;
      const isNewBest = diffStat.bestTime === null || this.timerSeconds < diffStat.bestTime;
      if (isNewBest) {
        diffStat.bestTime = this.timerSeconds;
      }
      this.savePlayerStats(stats);

      // Clear active game in storage
      localStorage.removeItem(STORAGE_KEY);

      // Fill win modal
      document.getElementById('win-time').textContent = this.formatTime(this.timerSeconds);
      document.getElementById('win-difficulty').textContent =
        this.difficulty.charAt(0).toUpperCase() + this.difficulty.slice(1);
      document.getElementById('win-mistakes').textContent = this.mistakes;
      document.getElementById('win-hints').textContent = this.hintsUsed;
      document.getElementById('win-best-badge').style.display = isNewBest ? 'inline-block' : 'none';

      setTimeout(() => {
        this.winModal.classList.remove('hidden');
      }, 500);
    }

    triggerGameOver() {
      this.isGameOver = true;
      this.stopTimer();
      setTimeout(() => {
        this.gameOverModal.classList.remove('hidden');
      }, 400);
    }

    // ==========================================
    // Rendering & Highlights
    // ==========================================

    renderBoard() {
      this.boardElem.innerHTML = '';

      for (let r = 0; r < 9; r++) {
        for (let c = 0; c < 9; c++) {
          const cell = document.createElement('div');
          cell.className = 'cell';
          cell.dataset.row = r;
          cell.dataset.col = c;

          // Box borders styling
          if (c % 3 === 2 && c !== 8) cell.classList.add('border-r-thick');
          if (r % 3 === 2 && r !== 8) cell.classList.add('border-b-thick');

          const isInitial = this.initialBoard[r][c] !== 0;
          if (isInitial) {
            cell.classList.add('cell-initial');
          }

          this.boardElem.appendChild(cell);
          this.renderCell(r, c, cell);
        }
      }

      this.updateHighlights();
    }

    renderCell(r, c, cellElem = null) {
      const cell = cellElem || this.getCellElement(r, c);
      if (!cell) return;

      const val = this.currentBoard[r][c];
      const isInitial = this.initialBoard[r][c] !== 0;

      cell.innerHTML = '';

      if (val !== 0) {
        const valSpan = document.createElement('span');
        valSpan.className = 'cell-value';
        valSpan.textContent = val;

        // Mistake styling
        if (!isInitial && this.solution && val !== this.solution[r][c]) {
          cell.classList.add('cell-error');
        } else {
          cell.classList.remove('cell-error');
        }

        cell.appendChild(valSpan);
      } else {
        cell.classList.remove('cell-error');

        // Render notes if present
        const notesSet = this.notes[r][c];
        if (notesSet && notesSet.size > 0) {
          const notesGrid = document.createElement('div');
          notesGrid.className = 'notes-grid';
          for (let n = 1; n <= 9; n++) {
            const noteSpan = document.createElement('span');
            noteSpan.className = 'note-num';
            if (notesSet.has(n)) {
              noteSpan.textContent = n;
            }
            notesGrid.appendChild(noteSpan);
          }
          cell.appendChild(notesGrid);
        }
      }
    }

    updateHighlights() {
      const conflicts = this.settings.highlightDuplicates
        ? window.SudokuEngine.getConflicts(this.currentBoard)
        : new Set();

      const sel = this.selectedCell;
      const selVal = sel ? this.currentBoard[sel.r][sel.c] : 0;
      const selBoxR = sel ? Math.floor(sel.r / 3) : -1;
      const selBoxC = sel ? Math.floor(sel.c / 3) : -1;

      for (let r = 0; r < 9; r++) {
        for (let c = 0; c < 9; c++) {
          const cell = this.getCellElement(r, c);
          if (!cell) continue;

          cell.classList.remove(
            'cell-selected',
            'cell-highlight-related',
            'cell-highlight-match',
            'cell-conflict'
          );

          // Conflict highlight
          if (conflicts.has(`${r},${c}`)) {
            cell.classList.add('cell-conflict');
          }

          if (!sel) continue;

          // Selected cell
          if (r === sel.r && c === sel.c) {
            cell.classList.add('cell-selected');
            continue;
          }

          // Same number match highlight
          const cellVal = this.currentBoard[r][c];
          if (selVal !== 0 && cellVal === selVal) {
            cell.classList.add('cell-highlight-match');
          }

          // Related row, col, or 3x3 block
          if (this.settings.highlightRelated) {
            const inSameRow = r === sel.r;
            const inSameCol = c === sel.c;
            const inSameBox = Math.floor(r / 3) === selBoxR && Math.floor(c / 3) === selBoxC;
            if (inSameRow || inSameCol || inSameBox) {
              cell.classList.add('cell-highlight-related');
            }
          }
        }
      }
    }

    updateNumberPadCounts() {
      const counts = window.SudokuEngine.getRemainingCounts(this.currentBoard);

      this.numberButtons.forEach(btn => {
        const num = parseInt(btn.dataset.num, 10);
        const countBadge = btn.querySelector('.num-count');
        const remaining = counts[num];

        if (countBadge) {
          countBadge.textContent = remaining;
        }

        if (remaining <= 0) {
          btn.classList.add('num-completed');
        } else {
          btn.classList.remove('num-completed');
        }
      });
    }

    getCellElement(r, c) {
      return this.boardElem.querySelector(`.cell[data-row="${r}"][data-col="${c}"]`);
    }

    // ==========================================
    // Timer & Status Bar
    // ==========================================

    startTimer() {
      this.stopTimer();
      this.timerInterval = setInterval(() => {
        if (!this.isPaused && !this.isWon && !this.isGameOver) {
          this.timerSeconds++;
          this.timerElem.textContent = this.formatTime(this.timerSeconds);
        }
      }, 1000);
    }

    stopTimer() {
      if (this.timerInterval) {
        clearInterval(this.timerInterval);
        this.timerInterval = null;
      }
    }

    togglePause(forceState = null) {
      if (this.isWon || this.isGameOver) return;

      this.isPaused = forceState !== null ? forceState : !this.isPaused;

      if (this.isPaused) {
        this.boardElem.classList.add('board-blurred');
        this.pauseOverlay.classList.remove('hidden');
        this.btnPause.innerHTML = '<span class="icon">▶</span>';
        this.btnPause.title = 'Resume game';
      } else {
        this.boardElem.classList.remove('board-blurred');
        this.pauseOverlay.classList.add('hidden');
        this.btnPause.innerHTML = '<span class="icon">⏸</span>';
        this.btnPause.title = 'Pause game';
      }
    }

    formatTime(sec) {
      const m = Math.floor(sec / 60);
      const s = sec % 60;
      return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    }

    updateStatsBar() {
      this.timerElem.textContent = this.formatTime(this.timerSeconds);
      if (this.settings.mistakeLimit) {
        this.mistakesElem.textContent = `${this.mistakes}/3`;
        if (this.mistakes >= 2) {
          this.mistakesElem.classList.add('mistakes-danger');
        } else {
          this.mistakesElem.classList.remove('mistakes-danger');
        }
      } else {
        this.mistakesElem.textContent = `${this.mistakes}`;
      }
      this.hintsCountElem.textContent = this.hintsUsed;
    }

    // ==========================================
    // Audio, Theme & Settings
    // ==========================================

    cycleTheme() {
      const current = document.documentElement.getAttribute('data-theme') || 'light';
      const next = current === 'dark' ? 'light' : 'dark';
      this.applyTheme(next);
      this.settings.theme = next;
      this.saveSettings();
    }

    applyTheme(theme) {
      let resolved = theme;
      if (theme === 'auto') {
        const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
        resolved = prefersDark ? 'dark' : 'light';
      }
      document.documentElement.setAttribute('data-theme', resolved);
      this.btnThemeToggle.innerHTML = resolved === 'dark' ? '☀️' : '🌙';
      this.btnThemeToggle.title = `Switch to ${resolved === 'dark' ? 'light' : 'dark'} mode`;
    }

    updateAudioButtonState() {
      const isMuted = this.sound.isMuted();
      this.btnAudioToggle.innerHTML = isMuted ? '🔇' : '🔊';
      this.btnAudioToggle.title = isMuted ? 'Unmute sounds' : 'Mute sounds';
    }

    openStatsModal() {
      const stats = this.loadPlayerStats();
      const container = document.getElementById('stats-content');
      if (!container) return;

      const diffs = ['easy', 'medium', 'hard', 'expert'];
      let html = '<div class="stats-grid">';

      diffs.forEach(d => {
        const item = stats[d];
        const winRate = item.played > 0 ? Math.round((item.won / item.played) * 100) : 0;
        const bestFormatted = item.bestTime ? this.formatTime(item.bestTime) : '--:--';

        html += `
          <div class="stat-card">
            <h3>${d.charAt(0).toUpperCase() + d.slice(1)}</h3>
            <div class="stat-row"><span>Played:</span><strong>${item.played}</strong></div>
            <div class="stat-row"><span>Won:</span><strong>${item.won}</strong></div>
            <div class="stat-row"><span>Win Rate:</span><strong>${winRate}%</strong></div>
            <div class="stat-row"><span>Best Time:</span><strong>${bestFormatted}</strong></div>
          </div>
        `;
      });

      html += '</div>';
      container.innerHTML = html;
      this.statsModal.classList.remove('hidden');
    }

    // ==========================================
    // State Persistence
    // ==========================================

    saveGameState() {
      if (!this.initialBoard || this.isWon) return;

      const notesSerialized = this.notes.map(row =>
        row.map(cellSet => Array.from(cellSet))
      );

      const state = {
        difficulty: this.difficulty,
        initialBoard: this.initialBoard,
        currentBoard: this.currentBoard,
        solution: this.solution,
        notes: notesSerialized,
        mistakes: this.mistakes,
        hintsUsed: this.hintsUsed,
        timerSeconds: this.timerSeconds,
        savedAt: Date.now()
      };

      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
      } catch (e) {}
    }

    restoreGameState() {
      try {
        const raw = localStorage.getItem(STORAGE_KEY);
        if (!raw) return false;

        const state = JSON.parse(raw);
        if (!state.initialBoard || !state.currentBoard || !state.solution) return false;

        this.difficulty = state.difficulty || 'medium';
        this.difficultySelect.value = this.difficulty;
        this.initialBoard = state.initialBoard;
        this.currentBoard = state.currentBoard;
        this.solution = state.solution;

        this.notes = state.notes.map(row =>
          row.map(arr => new Set(arr))
        );

        this.mistakes = state.mistakes || 0;
        this.hintsUsed = state.hintsUsed || 0;
        this.timerSeconds = state.timerSeconds || 0;
        return true;
      } catch (e) {
        return false;
      }
    }
  }

  // Initialize app once DOM is loaded
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => new SudokuApp());
  } else {
    new SudokuApp();
  }
})();
