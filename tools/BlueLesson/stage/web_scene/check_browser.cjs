// Run against the exported single-file page, entirely in memory.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_BIN || undefined,
    args: process.env.SOFTWARE_GL ? ["--enable-unsafe-swiftshader", "--use-gl=angle", "--use-angle=swiftshader"] : []
  });
  const errors = [];
  const url = "http://127.0.0.1:35327/";
  try {
    const page = await browser.newPage();
    page.on("pageerror", e => errors.push(e.message));
    await page.route("**/*", route => {
      if (route.request().url() !== url) {
        errors.push(route.request().url().slice(0, 72));
        return route.abort();
      }
      return route.fulfill({path:path.resolve(process.argv[2]),contentType:"text/html; charset=utf-8"});
    });
    await page.goto(url + "#test");
    await page.waitForFunction(() => !!window.testStage);
    const background = () => page.evaluate(() => {
      const paint=document.getElementById("bg-paint");
      const isShown=node=>!!node && getComputedStyle(node).display!=="none";
      const lights=document.querySelectorAll("#bg-lights");
      return [document.getElementById("stage").dataset.background,
              paint.complete && paint.naturalWidth>0 && paint.src.startsWith("data:image/png;"),
              isShown(paint),isShown(document.getElementById("bg-art")),lights.length,isShown(lights[0])];
    });
    assert.deepEqual(await background(),["painted",true,true,false,0,false]);
    for(let j=0;j<2;j++){
      await page.keyboard.press("b");
      assert.deepEqual(await background(),["vector",true,false,true,1,true]);
      await page.keyboard.press("b");
      assert.deepEqual(await background(),["painted",true,true,false,1,false]);
    }
    console.log("PASS embedded harbor, background switching and light cache");
    for (const [width,height] of [[1920,1080],[1280,720],[390,844]]) {
      await page.setViewportSize({width,height});
      await page.waitForFunction(() => Math.abs(document.getElementById("stage")
        .getBoundingClientRect().width-Math.min(innerWidth,innerHeight*16/9))<0.1);
      for (const t of [3,7.6,10,17.8,0]) {
        const result = await page.evaluate(seconds => {
          testStage.at(seconds);
          const stage=document.getElementById("stage");
          const rect=stage.getBoundingClientRect();
          const inside=["brand","status","blue","chat","gift","paper","subtitle"].every(id=>{
            const r=document.getElementById(id).getBoundingClientRect();
            return !r.width || (r.top>=rect.top-1 && r.bottom<=rect.bottom+1 &&
              r.left>=rect.left-1 && r.right<=rect.right+1);
          });
          return [stage.dataset.scene,inside,!document.getElementById("gift").hidden,
              getComputedStyle(document.getElementById("paper")).display!=="none",
              document.getElementById("blue").width,testStage.gl.getError()];
        },t);
        assert.deepEqual(result,[t>=10?"draw":"talk",true,t===7.6,t>=10,t>=10?384:1152,0]);
      }
      console.log("PASS",width,height);
    }
    await page.addInitScript(() => {
      const Native=window.Audio;
      window.Audio=class extends Native {constructor(...args){super(...args);window.clip=this;}};
    });
    await page.goto(url);
    await page.reload();
    await page.waitForSelector("#stage.ready");
    await page.keyboard.press("2");
    await page.waitForSelector('#stage[data-scene="draw"]');
    await page.keyboard.press("1");
    await page.waitForSelector('#stage[data-scene="talk"]');
    await page.mouse.click(150,400);
    await page.waitForFunction(()=>!window.clip.paused && window.clip.currentTime > 0.1);
    const before=await page.evaluate(()=>window.clip.currentTime);
    await page.keyboard.press("b");
    await page.keyboard.press("b");
    assert.deepEqual(await background(),["painted",true,true,false,1,false]);
    assert.ok(await page.evaluate(t=>!window.clip.paused && window.clip.currentTime>=t,before));
    await page.keyboard.press("p");
    await page.waitForFunction(()=>document.getElementById("meter").textContent.includes("帧每秒"));
    console.log("Sample",await page.locator("#meter").textContent());
    await page.keyboard.press("Space");
    await page.waitForFunction(()=>window.clip.paused);
    assert.deepEqual(errors,[]);
    console.log("PASS local-only, switch, audio, meter");
  } finally { await browser.close(); }
})().catch(err=>{console.error(err);process.exitCode=1;});
