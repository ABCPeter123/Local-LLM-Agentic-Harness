const esbuild=require('esbuild');
const fs=require('fs');
const path=require('path');
const {createPalette}=require('./theme_palette.cjs');

const styles=fs.readdirSync(__dirname).filter(n=>n.endsWith('.css'))
  .map(n=>fs.readFileSync(path.join(__dirname,n),'utf8'));
const palette=createPalette(styles);

esbuild.build({
  entryPoints:['src.jsx'],bundle:true,minify:true,charset:'ascii',
  outfile:'../jarvis_react.js',loader:{'.woff2':'dataurl'},
  define:{'process.env.NODE_ENV':'"production"'},legalComments:'eof',
  banner:{css:palette.banner},
  plugins:[{name:'jarvis-theme',setup(build){
    build.onLoad({filter:/\.css$/},args=>{
      if(path.dirname(args.path)!==__dirname)return null;
      return {contents:palette.transform(fs.readFileSync(args.path,'utf8')),
        loader:'css',resolveDir:__dirname};
    });
  }}]
}).catch(()=>{process.exitCode=1;});
