/**
 * Lightweight Confetti Particle Animation
 */
(function (global) {
  'use strict';

  class ConfettiCelebration {
    constructor(canvasId = 'confetti-canvas') {
      this.canvas = document.getElementById(canvasId);
      this.ctx = this.canvas ? this.canvas.getContext('2d') : null;
      this.particles = [];
      this.animationId = null;
      this.colors = ['#3b82f6', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#ec4899', '#06b6d4'];

      if (this.canvas) {
        this.resize();
        window.addEventListener('resize', () => this.resize());
      }
    }

    resize() {
      if (!this.canvas) return;
      this.canvas.width = window.innerWidth;
      this.canvas.height = window.innerHeight;
    }

    start(durationMs = 4000) {
      if (!this.canvas) {
        this.canvas = document.getElementById('confetti-canvas');
        if (this.canvas) {
          this.ctx = this.canvas.getContext('2d');
          this.resize();
        } else {
          return;
        }
      }

      this.stop();
      this.resize();
      this.particles = [];

      const count = Math.min(160, Math.floor(window.innerWidth / 8));
      for (let i = 0; i < count; i++) {
        this.particles.push({
          x: Math.random() * this.canvas.width,
          y: Math.random() * -this.canvas.height * 0.5,
          w: Math.random() * 8 + 6,
          h: Math.random() * 6 + 4,
          color: this.colors[Math.floor(Math.random() * this.colors.length)],
          vx: (Math.random() - 0.5) * 3,
          vy: Math.random() * 3 + 3,
          rotation: Math.random() * 360,
          rotationSpeed: (Math.random() - 0.5) * 10,
          opacity: 1
        });
      }

      const startTime = performance.now();

      const animate = (time) => {
        const elapsed = time - startTime;
        if (elapsed > durationMs) {
          this.stop();
          return;
        }

        const fadeRatio = elapsed > durationMs - 1000 ? (durationMs - elapsed) / 1000 : 1;

        this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);

        for (const p of this.particles) {
          p.x += p.vx;
          p.y += p.vy;
          p.rotation += p.rotationSpeed;

          if (p.y > this.canvas.height) {
            p.y = -20;
            p.x = Math.random() * this.canvas.width;
          }

          this.ctx.save();
          this.ctx.translate(p.x, p.y);
          this.ctx.rotate((p.rotation * Math.PI) / 180);
          this.ctx.globalAlpha = Math.max(0, fadeRatio);
          this.ctx.fillStyle = p.color;
          this.ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
          this.ctx.restore();
        }

        this.animationId = requestAnimationFrame(animate);
      };

      this.animationId = requestAnimationFrame(animate);
    }

    stop() {
      if (this.animationId) {
        cancelAnimationFrame(this.animationId);
        this.animationId = null;
      }
      if (this.ctx && this.canvas) {
        this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
      }
      this.particles = [];
    }
  }

  global.ConfettiCelebration = ConfettiCelebration;
})(typeof window !== 'undefined' ? window : globalThis);
