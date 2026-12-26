import { View } from 'react-native';
import { color, size } from '../theme.mjs';

// Black fill on the progressTrack grey, 6 px high. Sizes are style units; fraction is clamped to 0..1.
export function ProgressBar({ fraction, width = size.progressBar.width, height = size.progressBar.height }) {
  const f = Number.isFinite(fraction) ? Math.min(1, Math.max(0, fraction)) : 0;
  return (
    <View style={{ width, height, backgroundColor: color.progressTrack, flexDirection: 'row' }}>
      {f > 0 ? <View style={{ width: width * f, height, backgroundColor: color.ink }} /> : null}
    </View>
  );
}
