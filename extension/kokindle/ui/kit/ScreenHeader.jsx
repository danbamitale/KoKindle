import { View } from 'react-native';
import { Text } from 'react-kindle';
import { size, space, type } from '../theme.mjs';
import { SORT_LABEL, nextSort } from '../logic.mjs';
import { Btn } from './Btn.jsx';
import { IconButton } from './IconButton.jsx';
import { textStyle } from './style.mjs';

const Next = ({ children, shift }) => <View style={{ marginLeft: space.headerGap, marginRight: shift ? -space.backShift : 0 }}>{children}</View>;

// SPEC §2.2: [Back] title block [Cover | List] [Sort v] [Search] [New folder]; no rule below, content 40 px under it.
// Back is drawn 28 px outside the content edge and the last icon likewise, so glyphs align with the margins.
// Every part is optional; crumb wins over count for the line above the title. onSort gets the next sort.
// tight: a summary line follows, 20 px under the header instead of the usual 40.
export function ScreenHeader({ onBack, crumb, count, title, view, onView, sort, sorts, onSort, onSearch, onNewFolder, tight }) {
  const above = crumb || count;
  const sortable = onSort && sorts && sorts.length > 1;
  const tail = onNewFolder ? 'newFolder' : onSearch ? 'search' : sortable ? 'sort' : 'view';
  return (
    <View style={{ alignSelf: 'stretch', marginTop: space.headerTop, marginBottom: tight ? space.leadTop : space.contentTop }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', height: size.headerRow }}>
        {onBack ? <View style={{ marginLeft: -space.backShift }}><IconButton icon="chevronLeft" label="Back" onPress={onBack} /></View> : null}
        <View style={{ flex: 1, justifyContent: 'center' }}>
          {above ? <Text numberOfLines={1} style={textStyle(type.meta, { bg: 'paper' })}>{above}</Text> : null}
          <Text numberOfLines={1} style={textStyle(type.screenTitle, { bg: 'paper' })}>{title}</Text>
        </View>
        {onView ? (
          <>
            <Next><IconButton icon="coverView" label="Cover view" selected={view === 'mosaic'}
              onPress={() => { if (view !== 'mosaic') onView('mosaic'); }} /></Next>
            <Next shift={tail === 'view'}><IconButton icon="listView" label="List view" selected={view === 'list'}
              onPress={() => { if (view !== 'list') onView('list'); }} /></Next>
          </>
        ) : null}
        {sortable ? (
          <Next><Btn iconRight="chevronDown" label={`Sort: ${SORT_LABEL[sort]}`} onPress={() => onSort(nextSort(sorts, sort))}>
            {SORT_LABEL[sort]}
          </Btn></Next>
        ) : null}
        {onSearch ? <Next shift={tail === 'search'}><IconButton icon="search" label="Search" onPress={onSearch} /></Next> : null}
        {onNewFolder ? <Next shift><IconButton icon="newFolder" label="New folder" onPress={onNewFolder} /></Next> : null}
      </View>
    </View>
  );
}
