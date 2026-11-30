#![allow(dead_code, unreachable_code, unused_assignments, unused_mut, unused_parens, unused_variables)]

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

mod rf {
    use pyo3::prelude::*;
    use pyo3::types::{PyBool, PyFloat, PyInt, PyList};

    pub fn read_int(value: &Bound<'_, PyAny>) -> PyResult<i64> {
        value.cast_exact::<PyInt>()?.extract()
    }

    pub fn read_float(value: &Bound<'_, PyAny>) -> PyResult<f64> {
        Ok(value.cast_exact::<PyFloat>()?.value())
    }

    pub fn read_bool(value: &Bound<'_, PyAny>) -> PyResult<bool> {
        Ok(value.cast_exact::<PyBool>()?.is_true())
    }

    pub fn read_ints(value: &Bound<'_, PyAny>) -> PyResult<Vec<i64>> {
        let list = value.cast_exact::<PyList>()?;
        let mut values = Vec::with_capacity(list.len());
        for item in list.iter() {
            values.push(read_int(&item)?);
        }
        Ok(values)
    }

    pub fn read_floats(value: &Bound<'_, PyAny>) -> PyResult<Vec<f64>> {
        let list = value.cast_exact::<PyList>()?;
        let mut values = Vec::with_capacity(list.len());
        for item in list.iter() {
            values.push(read_float(&item)?);
        }
        Ok(values)
    }

    #[inline]
    fn index_of(len: usize, index: i64) -> Option<usize> {
        let index = if index < 0 { index + len as i64 } else { index };
        usize::try_from(index).ok()
    }

    #[inline]
    pub fn get<T: Copy>(values: &[T], index: i64) -> Option<T> {
        values.get(index_of(values.len(), index)?).copied()
    }

    #[inline]
    pub fn at_mut<T>(values: &mut [T], index: i64) -> Option<&mut T> {
        values.get_mut(index_of(values.len(), index)?)
    }

    #[inline]
    pub fn exact_float(value: i64) -> Option<f64> {
        const LIMIT: i64 = 1 << 53;
        (-LIMIT..=LIMIT).contains(&value).then_some(value as f64)
    }

    #[inline]
    pub fn div_int(left: i64, right: i64) -> Option<f64> {
        div_float(exact_float(left)?, exact_float(right)?)
    }

    #[inline]
    pub fn div_float(left: f64, right: f64) -> Option<f64> {
        (right != 0.0).then(|| left / right)
    }

    #[inline]
    pub fn divmod(left: i64, right: i64) -> Option<(i64, i64)> {
        let quotient = left.checked_div(right)?;
        let remainder = left % right;
        if remainder != 0 && (remainder < 0) != (right < 0) {
            Some((quotient - 1, remainder + right))
        } else {
            Some((quotient, remainder))
        }
    }

    #[inline]
    pub fn pow_int(left: i64, right: i64) -> Option<i64> {
        left.checked_pow(u32::try_from(right).ok()?)
    }

    #[inline]
    pub fn pow_float(left: f64, right: f64) -> Option<f64> {
        if !left.is_finite() || !right.is_finite() || (left == 0.0 && right < 0.0) {
            return None;
        }
        let value = left.powf(right);
        value.is_finite().then_some(value)
    }

    #[inline]
    pub fn sqrt(value: f64) -> Option<f64> {
        (value >= 0.0 || value.is_nan()).then(|| value.sqrt())
    }

    #[inline]
    pub fn min<T: PartialOrd>(left: T, right: T) -> T {
        if right < left { right } else { left }
    }

    #[inline]
    pub fn max<T: PartialOrd>(left: T, right: T) -> T {
        if right > left { right } else { left }
    }

    pub struct Range {
        next: Option<i64>,
        stop: i64,
        step: i64,
    }

    impl Range {
        pub fn new(start: i64, stop: i64, step: i64) -> Option<Self> {
            (step != 0).then_some(Self { next: Some(start), stop, step })
        }
    }

    impl Iterator for Range {
        type Item = i64;

        fn next(&mut self) -> Option<i64> {
            let value = self.next?;
            if (self.step > 0 && value >= self.stop) || (self.step < 0 && value <= self.stop) {
                self.next = None;
                return None;
            }
            self.next = value.checked_add(self.step);
            Some(value)
        }
    }
}
