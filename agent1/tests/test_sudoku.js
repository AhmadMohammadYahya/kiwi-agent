/**
 * Automated test suite for Sudoku engine
 */
const { SudokuEngine } = require('../js/sudoku.js');

function assert(condition, message) {
  if (!condition) {
    throw new Error(`Assertion failed: ${message}`);
  }
}

console.log('Running Sudoku Engine Tests...\n');

// 1. Test grid generation across difficulties
const difficulties = ['easy', 'medium', 'hard', 'expert'];
const expectedRanges = {
  easy: { min: 38, max: 42 },
  medium: { min: 30, max: 34 },
  hard: { min: 25, max: 29 },
  expert: { min: 21, max: 26 }
};

for (const diff of difficulties) {
  process.stdout.write(`Testing generation for difficulty "${diff}"... `);
  const start = Date.now();
  const puzzle = SudokuEngine.generate(diff);
  const elapsed = Date.now() - start;

  assert(puzzle.initialBoard.length === 9, 'Initial board should have 9 rows');
  assert(puzzle.solution.length === 9, 'Solution should have 9 rows');

  let clueCount = 0;
  for (let r = 0; r < 9; r++) {
    for (let c = 0; c < 9; c++) {
      if (puzzle.initialBoard[r][c] !== 0) clueCount++;
    }
  }

  const range = expectedRanges[diff];
  assert(
    clueCount >= range.min && clueCount <= range.max,
    `Clue count for ${diff} expected between ${range.min} and ${range.max}, got ${clueCount}`
  );

  // Test that solution is a valid complete board
  assert(SudokuEngine.isCompleteAndValid(puzzle.solution, puzzle.solution), 'Generated solution must be valid and complete');

  // Test solver can find unique solution
  const solveResult = SudokuEngine.solve(puzzle.initialBoard);
  assert(solveResult.hasSolution, 'Puzzle must be solvable');
  assert(solveResult.isUnique, 'Puzzle must have unique solution');

  console.log(`PASS (${elapsed}ms, ${clueCount} clues)`);
}

// 2. Test conflict detection
console.log('\nTesting conflict detection...');
const conflictBoard = [
  [5, 5, 0, 0, 0, 0, 0, 0, 0], // Row duplicate
  [5, 0, 0, 0, 0, 0, 0, 0, 0], // Column duplicate with (0,0)
  [0, 0, 5, 0, 0, 0, 0, 0, 0], // Box duplicate in top-left box
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0]
];
const conflicts = SudokuEngine.getConflicts(conflictBoard);
assert(conflicts.has('0,0'), 'Cell (0,0) must be conflicted');
assert(conflicts.has('0,1'), 'Cell (0,1) must be conflicted');
assert(conflicts.has('1,0'), 'Cell (1,0) must be conflicted');
assert(conflicts.has('2,2'), 'Cell (2,2) must be conflicted');
console.log(`PASS (Identified ${conflicts.size} conflicting cells)`);

// 3. Test remaining counts
console.log('\nTesting remaining counts calculation...');
const testBoard = [
  [1, 2, 3, 4, 5, 6, 7, 8, 9],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0],
  [0, 0, 0, 0, 0, 0, 0, 0, 0]
];
const remaining = SudokuEngine.getRemainingCounts(testBoard);
for (let n = 1; n <= 9; n++) {
  assert(remaining[n] === 8, `Remaining count for digit ${n} should be 8, got ${remaining[n]}`);
}
console.log('PASS (Counts calculated accurately)');

console.log('\nAll Sudoku Engine Tests Passed Successfully! ✨');
