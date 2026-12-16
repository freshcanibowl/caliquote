import { useMemo, useState } from 'react';

const RATE_PER_KG = 18;
const KG_PER_FISH = 0.85;

export default function App() {
  const [mode, setMode] = useState('fish');
  const [value, setValue] = useState('3');
  const [error, setError] = useState('');

  const calculation = useMemo(() => {
    if (value === '') return null;

    const quantity = Number(value);
    if (!Number.isFinite(quantity) || quantity <= 0) return null;
    if (mode === 'fish' && !Number.isInteger(quantity)) return null;

    const kilograms = mode === 'fish' ? quantity * KG_PER_FISH : quantity;
    return {
      kilograms,
      total: kilograms * RATE_PER_KG,
    };
  }, [mode, value]);

  const switchMode = (nextMode) => {
    setMode(nextMode);
    setValue('');
    setError('');
  };

  const updateValue = (nextValue) => {
    setValue(nextValue);
    const quantity = Number(nextValue);
    if (nextValue === '') {
      setError('Enter a value to calculate your quote.');
    } else if (!Number.isFinite(quantity) || quantity <= 0) {
      setError('Please enter a value greater than zero.');
    } else if (mode === 'fish' && !Number.isInteger(quantity)) {
      setError('Fish mode accepts whole fish only. Partial fish are not allowed.');
    } else {
      setError('');
    }
  };

  const presets = mode === 'fish' ? ['1', '2', '3'] : ['0.5', '1.0', '1.5'];

  return (
    <main style={styles.page}>
      <section style={styles.card} aria-labelledby="title">
        <div style={styles.eyebrow}>CALIQUOTE</div>
        <h1 id="title" style={styles.title}>Siakap weight check</h1>
        <p style={styles.subtitle}>A quick quote for fresh Malaysian siakap.</p>

        <div style={styles.toggle} role="group" aria-label="Quote mode">
          <button
            type="button"
            onClick={() => switchMode('fish')}
            aria-pressed={mode === 'fish'}
            style={{ ...styles.toggleButton, ...(mode === 'fish' ? styles.activeToggle : {}) }}
          >
            Fish Mode
          </button>
          <button
            type="button"
            onClick={() => switchMode('kg')}
            aria-pressed={mode === 'kg'}
            style={{ ...styles.toggleButton, ...(mode === 'kg' ? styles.activeToggle : {}) }}
          >
            Kg Mode
          </button>
        </div>

        <label htmlFor="quantity" style={styles.label}>
          {mode === 'fish' ? 'Number of Fish' : 'Weight (kg)'}
        </label>
        <div style={styles.inputWrap}>
          <input
            id="quantity"
            type="number"
            min="0"
            step={mode === 'fish' ? '1' : '0.1'}
            value={value}
            onChange={(event) => updateValue(event.target.value)}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? 'quantity-error' : 'quantity-help'}
            placeholder={mode === 'fish' ? 'e.g. 3' : 'e.g. 1.5'}
            style={styles.input}
          />
          <span style={styles.suffix}>{mode === 'fish' ? 'fish' : 'kg'}</span>
        </div>
        <div id="quantity-help" style={styles.help}>
          {mode === 'fish' ? 'Whole fish only · estimated at 0.85 kg each' : 'Exact weight · decimals allowed'}
        </div>
        {error && <div id="quantity-error" role="alert" style={styles.error}>{error}</div>}

        <div style={styles.presetRow} aria-label="Presets">
          {presets.map((preset) => (
            <button
              type="button"
              key={preset}
              onClick={() => updateValue(preset)}
              style={styles.preset}
            >
              {preset} {mode === 'fish' ? 'fish' : 'kg'}
            </button>
          ))}
        </div>

        <div style={styles.result} aria-live="polite">
          <div style={styles.resultLabel}>Your quote</div>
          <div style={styles.total}>{calculation ? `RM${calculation.total.toFixed(2)}` : '—'}</div>
          <div style={styles.formula}>
            {calculation
              ? mode === 'fish'
                ? `${value} fish × 0.85 kg × RM18/kg`
                : `${value} kg × RM18/kg`
              : 'Enter a valid amount to see the formula'}
          </div>
          <div style={styles.badge}>{mode === 'fish' ? 'Estimated weight' : 'Exact weight'}</div>
        </div>

        <div style={styles.rate}>Rate: <strong>RM18/kg</strong></div>
      </section>
    </main>
  );
}

const styles = {
  page: {
    minHeight: '100vh',
    background: '#f4fbf9',
    color: '#173b3a',
    fontFamily: 'Arial, sans-serif',
    padding: '24px',
    boxSizing: 'border-box',
    display: 'flex',
    justifyContent: 'center',
    alignItems: 'flex-start',
  },
  card: {
    width: '100%',
    maxWidth: '420px',
    background: '#ffffff',
    borderRadius: '24px',
    padding: '28px 24px 24px',
    boxSizing: 'border-box',
    boxShadow: '0 12px 36px rgba(16, 84, 77, 0.12)',
  },
  eyebrow: { color: '#159a85', fontSize: '12px', fontWeight: '800', letterSpacing: '0.16em' },
  title: { margin: '8px 0 6px', fontSize: '30px', lineHeight: 1.1, letterSpacing: '-0.04em' },
  subtitle: { margin: '0 0 24px', color: '#66817f', fontSize: '15px', lineHeight: 1.5 },
  toggle: { display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '8px', padding: '5px', background: '#e8f3f0', borderRadius: '14px', marginBottom: '24px' },
  toggleButton: { border: 0, borderRadius: '10px', background: 'transparent', color: '#557572', padding: '12px 8px', fontSize: '14px', fontWeight: '700', cursor: 'pointer' },
  activeToggle: { background: '#159a85', color: '#ffffff', boxShadow: '0 4px 10px rgba(21, 154, 133, 0.25)' },
  label: { display: 'block', fontSize: '14px', fontWeight: '800', marginBottom: '8px' },
  inputWrap: { display: 'flex', alignItems: 'center', border: '2px solid #d9e9e5', borderRadius: '14px', overflow: 'hidden', background: '#fbfefd' },
  input: { flex: 1, minWidth: 0, border: 0, outline: 0, background: 'transparent', color: '#173b3a', padding: '15px 16px', fontSize: '22px', fontWeight: '700' },
  suffix: { color: '#6a8784', fontSize: '14px', fontWeight: '700', paddingRight: '16px' },
  help: { minHeight: '18px', color: '#78918e', fontSize: '12px', marginTop: '7px' },
  error: { color: '#b33f3f', background: '#fff1f0', borderRadius: '9px', padding: '9px 10px', fontSize: '12px', lineHeight: 1.4, marginTop: '8px' },
  presetRow: { display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: '8px', margin: '18px 0 24px' },
  preset: { border: '1px solid #b9d9d2', borderRadius: '10px', background: '#ffffff', color: '#147c6d', padding: '10px 4px', fontSize: '13px', fontWeight: '700', cursor: 'pointer' },
  result: { background: '#e8f7f2', borderRadius: '18px', padding: '20px', textAlign: 'center' },
  resultLabel: { color: '#4e7772', fontSize: '12px', fontWeight: '800', textTransform: 'uppercase', letterSpacing: '0.12em' },
  total: { color: '#0e796b', fontSize: '42px', fontWeight: '800', letterSpacing: '-0.04em', margin: '6px 0' },
  formula: { color: '#456b67', fontSize: '13px', lineHeight: 1.4 },
  badge: { display: 'inline-block', color: '#147c6d', background: '#c9ece3', borderRadius: '999px', padding: '6px 10px', fontSize: '11px', fontWeight: '800', marginTop: '14px' },
  rate: { textAlign: 'center', color: '#78918e', fontSize: '12px', marginTop: '18px' },
};
