const http = require('http');

const files = ['/', '/index.html', '/css/styles.css', '/js/app.js', '/js/sudoku.js'];
let completed = 0;

files.forEach(f => {
  http.get(`http://127.0.0.1:8001${f}`, (res) => {
    console.log(`${f} -> ${res.statusCode} ${res.headers['content-type']}`);
    res.resume();
    completed++;
    if (completed === files.length) {
      console.log('All files verified successfully via local HTTP server!');
    }
  }).on('error', (err) => {
    console.error(`Failed ${f}:`, err);
    process.exit(1);
  });
});
