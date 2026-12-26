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

const ContextualArchiveLabel = () => (
  <div style={{
    position: "absolute", top: 146, right: 70, zIndex: 30,
    padding: "9px 14px",
    border: "1px solid rgba(112,215,238,.62)",
    borderRadius: 999,
    backgroundColor: "rgba(5,10,22,.78)",
    color: "rgba(238,248,252,.96)",
    fontFamily: "Arial, Helvetica, sans-serif",
    fontSize: 14, fontWeight: 700, letterSpacing: 1.8,
    boxShadow: "0 4px 18px rgba(0,0,0,.32)",
  }}>
    ILLUSTRATIVE ARCHIVE
  </div>
);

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
        {/* Full-bleed blurred motion fills the frame while the complete source stays sharp in front. */}
        <OffthreadVideo
          src={staticFile(shot.src)}
          muted
          playbackRate={1}
          style={{
            width: 1080, height: 1920, position: "absolute", top: 0, left: 0,
            objectFit: "cover",
            transform: "scale(1.10)",
            filter: "blur(34px) brightness(.34) saturate(1.18)",
          }}
        />
        <OffthreadVideo
          src={staticFile(shot.src)}
          muted
          playbackRate={1}
          style={{
            width: 1080, height: 1920, position: "absolute", top: 0, left: 0,
            objectFit: "contain",
            filter: "contrast(1.08) saturate(1.12) brightness(1.025) drop-shadow(0 18px 38px rgba(0,0,0,.55))",
          }}
        />
        {shot.visual_role === "contextual_archive" && <ContextualArchiveLabel/>}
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
      {shot.visual_role === "contextual_archive" && <ContextualArchiveLabel/>}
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
      position: "absolute", left: 72, right: 72, bottom: 250,
      display: "flex", flexDirection: "column", alignItems: "flex-start",
      opacity: progress,
      transform: "translateY(" + interpolate(progress, [0, 1], [18, 0]) + "px)",
      pointerEvents: "none",
    }}>
      <div style={{width: 52, height: 4, backgroundColor: cyan, marginBottom: 18,
        boxShadow: "0 0 18px rgba(112,215,238,.35)"}}/>
      <div style={{
        color: white, fontFamily: "Arial, Helvetica, sans-serif", fontSize: 48,
        fontWeight: 700, lineHeight: 1.12, letterSpacing: -0.8, maxWidth: 930,
        textShadow: "0 3px 18px rgba(0,0,0,.95)",
      }}>{cue.text}</div>
    </div>
  );
};

const SceneOverlay = ({scene, sceneIndex, totalScenes, totalFrames, globalStart, title, hook}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const titleIn = interpolate(frame, [3, 18], [0, 1], clamp);
  const titleOut = interpolate(frame, [55, 85], [1, 0], clamp);
  const titleOpacity = Math.min(titleIn, titleOut);
  const cue = (scene.subtitles || []).find(item => frame >= item.startFrame && frame < item.endFrame);
  const progress = Math.min(1, (globalStart + frame) / Math.max(1, totalFrames));
  const first = sceneIndex === 0;
  const last = sceneIndex === totalScenes - 1;
  const remaining = Math.max(0, scene.duration_in_frames - frame);
  return (
    <AbsoluteFill style={{pointerEvents: "none"}}>
      <div style={{
        position: "absolute", inset: 0,
        background: "linear-gradient(180deg, rgba(3,7,18,.70) 0%, rgba(3,7,18,.24) 17%, rgba(3,7,18,0) 38%, rgba(3,7,18,.04) 68%, rgba(3,7,18,.72) 100%)",
      }}/>
      <div style={{
        position: "absolute", top: 74, left: 70, right: 70,
        display: "flex", justifyContent: "space-between", alignItems: "center",
        color: "rgba(222,236,249,.78)", fontFamily: "Arial, sans-serif",
        fontSize: 19, fontWeight: 700, letterSpacing: 3,
      }}>
        <span>BEYOND TOMORROW</span>
        <span>{String(sceneIndex + 1).padStart(2,"0")} / {String(totalScenes).padStart(2,"0")}</span>
      </div>
      <div style={{
        position: "absolute", top: 116, left: 70, right: 70, height: 3,
        backgroundColor: "rgba(170,201,222,.16)",
      }}>
        <div style={{width: String(progress * 100) + "%", height: 3, backgroundColor: cyan,
          boxShadow: "0 0 14px rgba(112,215,238,.55)"}}/>
      </div>
      <div style={{
        position: "absolute", top: 220, left: 72, right: 72,
        opacity: titleOpacity,
        transform: "translateY(" + interpolate(titleOpacity, [0,1], [18,0]) + "px)",
      }}>
        <div style={{color: cyan, fontFamily: "Arial, sans-serif", fontSize: 20,
          letterSpacing: 3.5, fontWeight: 700, marginBottom: 16}}>
          {first ? "THE DISCOVERY" : "FIELD NOTE 0" + String(sceneIndex + 1)}
        </div>
        <div style={{
          color: white, fontFamily: "Arial, Helvetica, sans-serif", fontSize: 59,
          lineHeight: 1.04, fontWeight: 800, letterSpacing: -1.5, maxWidth: 920,
          textShadow: "0 4px 24px rgba(0,0,0,.85)",
        }}>{scene.caption}</div>
        {first && <div style={{color: "rgba(238,245,251,.86)", fontFamily: "Arial, sans-serif",
          fontSize: 27, lineHeight: 1.25, marginTop: 18, maxWidth: 880}}>
          {hook || title}
        </div>}
      </div>
      {cue && <Caption cue={cue} frame={frame}/>}
      <div style={{
        position: "absolute", left: 72, right: 72, bottom: 114,
        display: "flex", justifyContent: "space-between", alignItems: "center",
        color: "rgba(183,203,221,.78)", fontFamily: "Arial, sans-serif",
        fontSize: 16, letterSpacing: 1.2,
      }}>
        <span>{scene.shots && scene.shots.length ? scene.shots[0].source_label : "SCIENCE DOCUMENTARY"}</span>
        <span>{last && remaining < fps * 3 ? "FOLLOW FOR THE NEXT DISCOVERY" : "EVIDENCE FIRST  •  CURIOSITY ALWAYS"}</span>
      </div>
    </AbsoluteFill>
  );
};

const SceneTimeline = ({scene, sceneIndex, scenes, title, hook, totalFrames, globalStart}) => {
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
        totalFrames={totalFrames} globalStart={globalStart} title={title} hook={hook}/>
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

export const BeyondTomorrow = ({title, hook, durationInFrames, scenes, music}) => {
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
          <SceneTimeline scene={scene} sceneIndex={index} scenes={scenes}
            title={title} hook={hook} totalFrames={durationInFrames} globalStart={starts[index]}/>
        </Sequence>
      ))}
      {music && <MusicBed music={music}/>} 
    </AbsoluteFill>
  );
};
