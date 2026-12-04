/**
 * Sudoku Engine
 * Handles board generation, solving, candidate analysis, conflict detection, and validation.
 */
(function (global) {
  'use strict';

  class SudokuEngine {
    static BLANK = 0;

    static DIFFICULTIES = {
      easy: { targetClues: 40, label: 'Easy' },
      medium: { targetClues: 32, label: 'Medium' },
      hard: { targetClues: 27, label: 'Hard' },
      expert: { targetClues: 23, label: 'Expert' }
    };

    static createEmptyGrid() {
      return Array.from({ length: 9 }, () => Array(9).fill(0));
    }

    static copyGrid(grid) {
      return grid.map(row => [...row]);
    }

    static shuffle(array) {
      const arr = [...array];
      for (let i = arr.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [arr[i], arr[j]] = [arr[j], arr[i]];
      }
      return arr;
    }

    /**
     * Checks if placing num at grid[row][col] is valid
     */
    static isValid(grid, row, col, num) {
      for (let c = 0; c < 9; c++) {
        if (c !== col && grid[row][c] === num) return false;
      }
      for (let r = 0; r < 9; r++) {
        if (r !== row && grid[r][col] === num) return false;
      }
      const boxRow = Math.floor(row / 3) * 3;
      const boxCol = Math.floor(col / 3) * 3;
      for (let r = 0; r < 3; r++) {
        for (let c = 0; c < 3; c++) {
          const currR = boxRow + r;
          const currC = boxCol + c;
          if ((currR !== row || currC !== col) && grid[currR][currC] === num) {
            return false;
          }
        }
      }
      return true;
    }

    /**
     * Finds the next empty cell, using Minimum Remaining Values (MRV) heuristic
     * for faster solver performance.
     */
    static findBestEmptyCell(grid) {
      let minCandidates = 10;
      let bestPos = null;

      for (let r = 0; r < 9; r++) {
        for (let c = 0; c < 9; c++) {
          if (grid[r][c] === 0) {
            let candidates = 0;
            for (let num = 1; num <= 9; num++) {
              if (this.isValid(grid, r, c, num)) {
                candidates++;
              }
            }
            if (candidates < minCandidates) {
              minCandidates = candidates;
              bestPos = [r, c];
              if (candidates === 0) return [r, c]; // Dead end, backtrack immediately
              if (candidates === 1) return [r, c]; // Only one choice
            }
          }
        }
      }
      return bestPos;
    }

    /**
     * Fills an empty grid completely to create a valid random solved Sudoku board.
     */
    static fillGrid(grid) {
      const pos = this.findBestEmptyCell(grid);
      if (!pos) return true; // Grid complete

      const [r, c] = pos;
      const numbers = this.shuffle([1, 2, 3, 4, 5, 6, 7, 8, 9]);

      for (const num of numbers) {
        if (this.isValid(grid, r, c, num)) {
          grid[r][c] = num;
          if (this.fillGrid(grid)) return true;
          grid[r][c] = 0;
        }
      }
      return false;
    }

    /**
     * Solves a grid and returns the solved 9x9 grid, or null if unsolvable.
     * Also attaches .hasSolution, .isUnique, and .solution for analysis convenience.
     */
    static solve(grid) {
      const copy = this.copyGrid(grid);

      const solveHelper = (g) => {
        const pos = this.findBestEmptyCell(g);
        if (!pos) return true;

        const [r, c] = pos;
        for (let num = 1; num <= 9; num++) {
          if (this.isValid(g, r, c, num)) {
            g[r][c] = num;
            if (solveHelper(g)) return true;
            g[r][c] = 0;
          }
        }
        return false;
      };

      if (solveHelper(copy)) {
        const solCount = this.countSolutions(this.copyGrid(grid), { count: 0 }, 2);
        copy.hasSolution = true;
        copy.isUnique = solCount === 1;
        copy.solution = copy;
        return copy;
      }
      return {
        hasSolution: false,
        isUnique: false,
        solution: null
      };
    }

    /**
     * Counts solutions up to `limit`. Returns count (e.g. 1 if unique, 2 if multiple).
     */
    static countSolutions(grid, countRef = { count: 0 }, limit = 2) {
      const pos = this.findBestEmptyCell(grid);
      if (!pos) {
        countRef.count++;
        return countRef.count;
      }

      const [r, c] = pos;
      for (let num = 1; num <= 9; num++) {
        if (this.isValid(grid, r, c, num)) {
          grid[r][c] = num;
          this.countSolutions(grid, countRef, limit);
          grid[r][c] = 0;
          if (countRef.count >= limit) {
            return countRef.count;
          }
        }
      }
      return countRef.count;
    }

    /**
     * Generates a new puzzle with a guaranteed unique solution.
     */
    static generate(difficulty = 'medium') {
      const diffKey = this.DIFFICULTIES[difficulty] ? difficulty : 'medium';
      const config = this.DIFFICULTIES[diffKey];

      // Step 1: Create a random fully filled valid board
      const solution = this.createEmptyGrid();
      this.fillGrid(solution);

      // Step 2: Dig holes while preserving unique solution
      const puzzle = this.copyGrid(solution);

      // List of all 81 coordinates
      const positions = [];
      for (let r = 0; r < 9; r++) {
        for (let c = 0; c < 9; c++) {
          positions.push([r, c]);
        }
      }
      const shuffledPositions = this.shuffle(positions);

      let cluesRemaining = 81;
      for (const [r, c] of shuffledPositions) {
        if (cluesRemaining <= config.targetClues) break;

        const temp = puzzle[r][c];
        puzzle[r][c] = 0;

        const countRef = { count: 0 };
        const testGrid = this.copyGrid(puzzle);
        this.countSolutions(testGrid, countRef, 2);

        if (countRef.count === 1) {
          cluesRemaining--;
        } else {
          // Restoring cell since removal creates non-unique solutions
          puzzle[r][c] = temp;
        }
      }

      return {
        initialBoard: this.copyGrid(puzzle),
        currentBoard: this.copyGrid(puzzle),
        solution: solution,
        cluesCount: cluesRemaining,
        difficulty: diffKey
      };
    }

    /**
     * Identifies all conflicting cells on the current board.
     * Returns a 2D boolean array or Set of conflicting "r,c" coordinates.
     */
    static getConflicts(grid) {
      const conflicts = new Set();

      // Check rows
      for (let r = 0; r < 9; r++) {
        const seen = new Map();
        for (let c = 0; c < 9; c++) {
          const val = grid[r][c];
          if (val !== 0) {
            if (seen.has(val)) {
              conflicts.add(`${r},${c}`);
              conflicts.add(`${r},${seen.get(val)}`);
            } else {
              seen.set(val, c);
            }
          }
        }
      }

      // Check columns
      for (let c = 0; c < 9; c++) {
        const seen = new Map();
        for (let r = 0; r < 9; r++) {
          const val = grid[r][c];
          if (val !== 0) {
            if (seen.has(val)) {
              conflicts.add(`${r},${c}`);
              conflicts.add(`${seen.get(val)},${c}`);
            } else {
              seen.set(val, r);
            }
          }
        }
      }

      // Check 3x3 blocks
      for (let b = 0; b < 9; b++) {
        const startR = Math.floor(b / 3) * 3;
        const startC = (b % 3) * 3;
        const seen = new Map();

        for (let r = 0; r < 3; r++) {
          for (let c = 0; c < 3; c++) {
            const currR = startR + r;
            const currC = startC + c;
            const val = grid[currR][currC];
            if (val !== 0) {
              if (seen.has(val)) {
                conflicts.add(`${currR},${currC}`);
                const [prevR, prevC] = seen.get(val);
                conflicts.add(`${prevR},${prevC}`);
              } else {
                seen.set(val, [currR, currC]);
              }
            }
          }
        }
      }

      return conflicts;
    }

    /**
     * Checks if board is completely and correctly solved
     */
    static isCompleteAndValid(grid, solution) {
      for (let r = 0; r < 9; r++) {
        for (let c = 0; c < 9; c++) {
          if (grid[r][c] === 0) return false;
          if (solution && grid[r][c] !== solution[r][c]) return false;
        }
      }
      return this.getConflicts(grid).size === 0;
    }

    /**
     * Calculates remaining counts for digits 1-9
     */
    static getRemainingCounts(grid) {
      const counts = Array(10).fill(9);
      counts[0] = 0;
      for (let r = 0; r < 9; r++) {
        for (let c = 0; c < 9; c++) {
          const val = grid[r][c];
          if (val >= 1 && val <= 9) {
            counts[val]--;
          }
        }
      }
      return counts;
    }
  }

  global.SudokuEngine = SudokuEngine;
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = SudokuEngine;
    module.exports.SudokuEngine = SudokuEngine;
  }
})(typeof window !== 'undefined' ? window : globalThis);
