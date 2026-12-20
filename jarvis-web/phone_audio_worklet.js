class JarvisPhoneCapture extends AudioWorkletProcessor {
  constructor(){
    super();
    this.buffer=new Float32Array(1024);
    this.offset=0;
  }
  process(inputs){
    const input=inputs[0]?.[0];
    if(!input)return true;
    let index=0;
    while(index<input.length){
      const count=Math.min(input.length-index,this.buffer.length-this.offset);
      this.buffer.set(input.subarray(index,index+count),this.offset);
      this.offset+=count;index+=count;
      if(this.offset===this.buffer.length){
        this.port.postMessage(this.buffer,[this.buffer.buffer]);
        this.buffer=new Float32Array(1024);this.offset=0;
      }
    }
    return true;
  }
}
registerProcessor('jarvis-phone-capture',JarvisPhoneCapture);
