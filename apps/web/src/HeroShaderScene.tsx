import {ShaderGradient,ShaderGradientCanvas} from '@shadergradient/react';

export default function HeroShaderScene(){
 return <ShaderGradientCanvas style={{position:'absolute',inset:0}} pixelDensity={1} fov={45} pointerEvents="none" lazyLoad={false} powerPreference="low-power"><ShaderGradient control="props" type="plane" animate="on" color1="#b1d8f7" color2="#797fc6" color3="#c3e7df" lightType="3d" brightness={1.1} grain="off" cDistance={3.6} cPolarAngle={90} cAzimuthAngle={0} rotationX={0} rotationY={10} rotationZ={30} uSpeed={0.12} uStrength={2.2} uDensity={1.4} uFrequency={4.5} reflection={0}/></ShaderGradientCanvas>;
}
