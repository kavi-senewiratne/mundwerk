// Mach das! – AudioWorklet: reicht Mono-Float32-Blöcke an das Offscreen-Dokument weiter.
class RecorderProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.active = true;
    this.port.onmessage = (e) => {
      if (e.data === "stop") this.active = false;
    };
  }

  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (this.active && channel && channel.length) {
      this.port.postMessage(new Float32Array(channel));
    }
    return this.active;
  }
}

registerProcessor("recorder-processor", RecorderProcessor);
