# K05 Official Source Excerpt

## 1. React

- https://react.dev/learn/managing-state
- https://react.dev/reference/react/useReducer
- https://react.dev/learn/scaling-up-with-reducer-and-context
- Pinned commit: `2e6dca162985d438d7a834b339d89177cf0a92b9`

`useReducer` signature:

```js
const [state, dispatch] = useReducer(reducer, initialArg, init?);
```

Key points:

- Component state is the component's "memory";
- Local state uses `useState`;
- Cross-component sharing: lift state to a common parent;
- Complex state logic: use `useReducer`;
- Avoid prop drilling: use Context;
- At larger scale: `useReducer` + Context.

## 2. Vue

- https://vuejs.org/guide/scaling-up/state-management.html
- Pinned commit: `f66b5825d64a722ea6abc6eaae9974aa09c0c109`

`ref` counter:

```vue
<script setup>
import { ref } from 'vue'

const count = ref(0)
function increment() {
  count.value++
}
</script>
```

Key points:

- Each component instance manages its own reactive state;
- One-way data flow: state → view → actions;
- Cross-component sharing: lift state to a common parent, then use props/emits;
- At larger scale: a global singleton store, or Pinia;
- `ref` / `reactive` / `computed` can all serve as the basis for a store.

## 3. Comparison

| Dimension | React | Vue |
|---|---|---|
| Local state | `useState` | `ref` / `reactive` |
| Update model | Immutable updates via setter | Mutate the reactive object directly |
| Complex state | `useReducer` | Composables / Pinia actions |
| Avoid prop drilling | Context | `provide/inject` |
| Global state | Context + reducer / external library | Global singleton / Pinia / Vuex |

> The above is an excerpt from the official docs and source.
