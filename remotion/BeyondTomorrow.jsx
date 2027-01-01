import React from "react";
import {
  AbsoluteFill, Audio, Easing, Img, OffthreadVideo, Sequence, interpolate,
  staticFile, useCurrentFrame, useVideoConfig,
} from "remotion";

const clamp = {extrapolateLeft: "clamp", extrapolateRight: "clamp"};
const smooth = {...clamp, easing: Easing.inOut(Easing.cubic)};
const navy = "#050a16";
const cyan = "#70d7ee";
const white = "#f5f8fc";

const ContextualArchiveLabel = ({label}) => {
  if (!label) return null;
  return (
    <div style={{
      position: "absolute", top: 148, right: 70, zIndex: 30,
      maxWidth: 560, padding: "8px 13px",
      border: "1px solid rgba(112,215,238,.55)",
      borderRadius: 999,
      backgroundColor: "rgba(5,10,22,.64)",
      color: "rgba(238,248,252,.96)",
      fontFamily: "Arial, Helvetica, sans-serif",
      fontSize: 13, fontWeight: 700, letterSpacing: 1.25,
      textShadow: "0 2px 8px rgba(0,0,0,.55)",
    }}>
      {label}
    </div>
  );
};

const SceneShot = ({shot, duration, fadeIn = true, fadeOut = true, motionDirection = 1}) => {
  const frame = useCurrentFrame();
  const fadeFrames = Math.min(18, Math.max(1, Math.floor(duration / 4)));
  const opacityIn = fadeIn ? interpolate(frame, [0, fadeFrames], [0, 1], smooth) : 1;
  const opacityOut = fadeOut ? interpolate(frame, [Math.max(0, duration - fadeFrames), duration], [1, 0], smooth) : 1;
  const opacity = Math.min(opacityIn, opacityOut);
  // Subtle but visible Ken Burns movement keeps verified stills feeling like editorial shots.
  // Alternate direction between the two beats in each scene to avoid a repetitive slideshow.
  const zoom = interpolate(frame, [0, Math.max(1, duration)], [1.02, 1.10], smooth);
  const drift = interpolate(
    frame, [0, Math.max(1, duration)],
    [-22 * motionDirection, 22 * motionDirection], smooth,
  );
  const driftY = interpolate(
    frame, [0, Math.max(1, duration)],
    [12 * motionDirection, -12 * motionDirection], smooth,
  );

  if (shot.kind === "video") {
    return (
      <AbsoluteFill style={{opacity, overflow: "hidden", backgroundColor: navy}}>
        {/* The portrait crop fills the whole canvas; no reduced foreground or blurred duplicate. */}
        <OffthreadVideo
          src={staticFile(shot.src)}
          muted
          playbackRate={1}
          style={{
            width: 1080, height: 1920, position: "absolute", top: 0, left: 0,
            objectFit: "cover",
            objectPosition: shot.object_position || "50% 50%",
            filter: "contrast(1.07) saturate(1.10) brightness(1.015)",
          }}
        />
        {shot.visual_label && <ContextualArchiveLabel label={shot.visual_label}/>}
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill style={{opacity, overflow: "hidden", backgroundColor: navy}}>
      <Img
        src={staticFile(shot.src)}
        style={{
          width: 1080, height: 1920, objectFit: "cover",
          transform: "scale(" + zoom + ") translate3d(" + drift + "px, " + driftY + "px, 0)",
          filter: "contrast(1.08) saturate(1.12) brightness(1.025)",
        }}
      />
      {shot.visual_label && <ContextualArchiveLabel label={shot.visual_label}/>}
    </AbsoluteFill>
  );
};

const Caption = ({cue, frame}) => {
  if (!cue) return null;
  // Keep interpolation input points strictly increasing even for short Whisper cues.
  // A fixed 8-frame fade-in + 5-frame fade-out can collide on 13-frame captions.
  const cueDuration = Math.max(0, cue.endFrame - cue.startFrame);
  const fadeFrames = Math.min(4, Math.floor((cueDuration - 1) / 2));
  const progress = fadeFrames < 1 ? 1 : interpolate(
    frame,
    [cue.startFrame, cue.startFrame + fadeFrames, cue.endFrame - fadeFrames, cue.endFrame],
    [0, 1, 1, 0],
    clamp,
  );
  return (
    <div style={{
      position: "absolute", left: 92, right: 92, bottom: 150,
      display: "flex", flexDirection: "column", alignItems: "center",
      opacity: progress,
      transform: "translateY(" + interpolate(progress, [0, 1], [10, 0]) + "px)",
      pointerEvents: "none",
    }}>
      <div style={{
        color: white, fontFamily: "Arial, Helvetica, sans-serif", fontSize: 46,
        fontWeight: 750, lineHeight: 1.12, letterSpacing: -0.45, maxWidth: 920,
        textAlign: "center",
        textShadow: "0 2px 5px rgba(0,0,0,.98), 0 0 18px rgba(0,0,0,.82)",
      }}>{cue.text}</div>
    </div>
  );
};

const SceneOverlay = ({scene, sceneIndex, totalScenes, totalFrames, globalStart, title, hook, brandLogo}) => {
  const frame = useCurrentFrame();
  const openingOpacity = Math.min(
    interpolate(frame, [0, 12], [0, 1], clamp),
    interpolate(frame, [64, 82], [1, 0], clamp),
  );
  const chapterOpacity = Math.min(
    interpolate(frame, [0, 8], [0, 1], clamp),
    interpolate(frame, [38, 52], [1, 0], clamp),
  );
  const cue = (scene.subtitles || []).find(item => frame >= item.startFrame && frame < item.endFrame);
  const progress = Math.min(1, (globalStart + frame) / Math.max(1, totalFrames));
  const first = sceneIndex === 0;
  return (
    <AbsoluteFill style={{pointerEvents: "none"}}>
      <div style={{
        position: "absolute", inset: 0,
        background: "linear-gradient(180deg, rgba(3,7,18,.38) 0%, rgba(3,7,18,.10) 18%, rgba(3,7,18,0) 42%, rgba(3,7,18,.02) 70%, rgba(3,7,18,.34) 100%)",
      }}/>
      {first && <div style={{
        position: "absolute", top: 62, left: 72,
        display: "flex", alignItems: "center", gap: 12,
        color: "rgba(236,246,255,.96)", fontFamily: "Arial, sans-serif",
        fontSize: 19, fontWeight: 800, letterSpacing: 2.6,
        textShadow: "0 2px 12px rgba(0,0,0,.8)",
      }}>
        {brandLogo && <Img
          src={staticFile(brandLogo)}
          style={{
            width: 44, height: 44, objectFit: "contain",
            borderRadius: 8, backgroundColor: "rgba(255,255,255,.96)",
            padding: 2, boxSizing: "border-box",
          }}
        />}
        <span>BEYOND TOMORROW</span>
      </div>}
      <div style={{
        position: "absolute", top: 112, left: 72, right: 72, height: 2,
        backgroundColor: "rgba(210,230,245,.18)",
      }}>
        <div style={{width: String(progress * 100) + "%", height: 2,
          backgroundColor: cyan, boxShadow: "0 0 12px rgba(112,215,238,.5)"}}/>
      </div>
      {first ? (
        <div style={{
          position: "absolute", top: 205, left: 74, right: 74,
          opacity: openingOpacity,
          transform: "translateY(" + interpolate(openingOpacity, [0,1], [12,0]) + "px)",
        }}>
          <div style={{
            color: white, fontFamily: "Arial, Helvetica, sans-serif",
            fontSize: 64, lineHeight: 1.02, fontWeight: 800,
            letterSpacing: -1.7, maxWidth: 930,
            textShadow: "0 3px 22px rgba(0,0,0,.92)",
          }}>{title || scene.caption}</div>
          {hook && <div style={{
            color: "rgba(240,247,252,.92)", fontFamily: "Arial, sans-serif",
            fontSize: 24, lineHeight: 1.22, marginTop: 17, maxWidth: 850,
            textShadow: "0 2px 14px rgba(0,0,0,.95)",
          }}>{hook}</div>}
        </div>
      ) : (
        <div style={{
          position: "absolute", top: 202, left: 76, right: 76,
          opacity: chapterOpacity,
          transform: "translateY(" + interpolate(chapterOpacity, [0,1], [8,0]) + "px)",
        }}>
          <div style={{
            color: cyan, fontFamily: "Arial, sans-serif", fontSize: 15,
            letterSpacing: 2.1, fontWeight: 700, marginBottom: 8,
            textShadow: "0 2px 12px rgba(0,0,0,.9)",
          }}>CHAPTER {String(sceneIndex + 1).padStart(2,"0")} / {String(totalScenes).padStart(2,"0")}</div>
          <div style={{
            color: white, fontFamily: "Arial, Helvetica, sans-serif",
            fontSize: 42, lineHeight: 1.08, fontWeight: 750,
            letterSpacing: -0.7, maxWidth: 900,
            textShadow: "0 3px 18px rgba(0,0,0,.92)",
          }}>{scene.caption}</div>
        </div>
      )}
      {cue && <Caption cue={cue} frame={frame}/>}
    </AbsoluteFill>
  );
};

const SceneTimeline = ({scene, sceneIndex, scenes, title, hook, totalFrames, globalStart, brandLogo}) => {
  const duration = scene.duration_in_frames;
  const split = Math.max(1, Math.floor(duration / 2));
  const fade = Math.min(18, Math.max(1, Math.floor(duration / 5)));
  const firstDuration = Math.min(duration, split + fade);
  const secondFrom = Math.max(0, split - fade);
  const secondDuration = Math.max(1, duration - secondFrom);
  const direction = sceneIndex % 2 === 0 ? 1 : -1;
  return (
    <AbsoluteFill style={{backgroundColor: navy}}>
      <Sequence from={0} durationInFrames={firstDuration}>
        <SceneShot shot={scene.shots[0]} duration={firstDuration} fadeIn={true} fadeOut={true}
          motionDirection={direction}/>
      </Sequence>
      <Sequence from={secondFrom} durationInFrames={secondDuration}>
        <SceneShot shot={scene.shots[1]} duration={secondDuration} fadeIn={true} fadeOut={false}
          motionDirection={-direction}/>
      </Sequence>
      <SceneOverlay scene={scene} sceneIndex={sceneIndex} totalScenes={scenes.length}
        totalFrames={totalFrames} globalStart={globalStart} title={title} hook={hook} brandLogo={brandLogo}/>
    </AbsoluteFill>
  );
};

const MusicBed = ({music, targetVolume = 0.085}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  const fadeFrames = Math.min(45, Math.max(1, Math.floor(durationInFrames / 20)));
  const fadeIn = interpolate(frame, [0, fadeFrames], [0, targetVolume], clamp);
  const fadeOut = interpolate(
    frame,
    [Math.max(0, durationInFrames - fadeFrames), durationInFrames],
    [targetVolume, 0],
    clamp,
  );
  return <Audio src={staticFile(music)} volume={Math.min(fadeIn, fadeOut)} loop/>;
};

export const BeyondTomorrow = ({title, hook, durationInFrames, scenes, music, brandLogo}) => {
  if (!Array.isArray(scenes) || scenes.length === 0) {
    return <AbsoluteFill style={{backgroundColor: navy}}/>;
  }
  let cursor = 0;
  const starts = scenes.map(scene => {
    const value = cursor;
    cursor += scene.duration_in_frames;
    return value;
  });
  return (
    <AbsoluteFill style={{backgroundColor: navy}}>
      {scenes.map((scene, index) => (
        <Sequence key={scene.scene_no} from={starts[index]} durationInFrames={scene.duration_in_frames}>
          <Audio src={staticFile(scene.voice)} volume={1}/>
          {scene.sfx && <Audio src={staticFile(scene.sfx)} volume={0.16}/>}
          <SceneTimeline scene={scene} sceneIndex={index} scenes={scenes}
            title={title} hook={hook} totalFrames={durationInFrames} globalStart={starts[index]} brandLogo={brandLogo}/>
        </Sequence>
      ))}
      {music && <MusicBed music={music}/>} 
    </AbsoluteFill>
  );
};
