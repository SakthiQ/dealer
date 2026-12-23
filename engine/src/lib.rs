use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

#[pyfunction]
fn ltv_within_limit(loan_minor: u64, collateral_minor: u64, numerator: u64, denominator: u64) -> PyResult<bool> {
    if collateral_minor == 0 || denominator == 0 || numerator > denominator {
        return Err(PyValueError::new_err("invalid LTV denominator or threshold"));
    }
    // Each product of two u64 values is exactly representable as a u128.
    Ok(u128::from(loan_minor) * u128::from(denominator)
        <= u128::from(collateral_minor) * u128::from(numerator))
}

#[pymodule]
fn dealer_engine(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(ltv_within_limit, module)?)?;
    Ok(())
}
