import React from "react";
import {Composition} from "remotion";
import {BeyondTomorrow} from "./BeyondTomorrow.jsx";
export const RemotionRoot = () => (
  <Composition
    id="BeyondTomorrow"
    component={BeyondTomorrow}
    durationInFrames={1}
    fps={30}
    width={1080}
    height={1920}
    defaultProps={{
      title: "Beyond Tomorrow",
      hook: "",
      durationInFrames: 1,
      scenes: [],
      music: "",
      brandLogo: "",
    }}
    calculateMetadata={({props}) => ({
      durationInFrames: Math.max(1, Number(props.durationInFrames || 1)),
    })}
  />
);
