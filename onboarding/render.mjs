import { instance } from '@viz-js/viz';
let input='';for await (const chunk of process.stdin) input+=chunk;
const viz=await instance();process.stdout.write(viz.renderString(input,{format:'svg'}));
