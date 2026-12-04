const SE = require('./js/sudoku.js');

console.log('Testing SudokuEngine...');
const p = SE.generate('easy');
console.log('Easy clues:', p.cluesCount);
const conflicts = SE.getConflicts(p.currentBoard);
console.log('Conflicts count:', conflicts.size);
const solved = SE.solve(p.initialBoard);
console.log('Solved equals solution:', JSON.stringify(solved) === JSON.stringify(p.solution));
console.log('Is complete:', SE.isCompleteAndValid(p.solution, p.solution));
const counts = SE.getRemainingCounts(p.currentBoard);
console.log('Remaining counts sample:', counts.slice(1));
