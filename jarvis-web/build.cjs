const esbuild = require('esbuild');
esbuild.buildSync({
  entryPoints: ['src.jsx'], bundle: true, minify: true, charset: 'ascii',
  outfile: '../jarvis_react.js', loader: {'.woff2': 'dataurl'},
  define: {'process.env.NODE_ENV': '"production"'}, legalComments: 'eof',
});
