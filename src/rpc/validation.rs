use std::collections::HashSet;

use serde::{Deserialize, Deserializer, de::Error};

pub(super) fn nonblank<'de, D: Deserializer<'de>>(input: D) -> Result<String, D::Error> {
    let id = String::deserialize(input)?;
    if valid_id(&id) {
        Ok(id)
    } else {
        Err(serde::de::Error::custom(
            "expected a nonempty object or document ID",
        ))
    }
}

pub(super) fn valid_id(id: &str) -> bool {
    !id.trim().is_empty() && !id.contains('\0')
}

pub(super) fn optional_label<'de, D: Deserializer<'de>>(
    input: D,
) -> Result<Option<String>, D::Error> {
    let label = Option::<String>::deserialize(input)?;
    if let Some(label) = label {
        let label = label.trim();
        if !valid_id(label) || label.chars().count() > 128 {
            return Err(D::Error::custom("use a label of 1 to 128 characters"));
        }
        return Ok(Some(label.to_owned()));
    }
    Ok(None)
}

pub(super) fn absolute_file(path: &str, extensions: &[&str]) -> bool {
    let file = std::path::Path::new(path);
    valid_id(path)
        && file.is_absolute()
        && file
            .extension()
            .and_then(std::ffi::OsStr::to_str)
            .is_some_and(|ext| {
                extensions
                    .iter()
                    .any(|allowed| ext.eq_ignore_ascii_case(allowed))
            })
}

pub(super) fn identifier(name: &str) -> bool {
    let mut bytes = name.bytes();
    name.len() <= 64
        && bytes
            .next()
            .is_some_and(|byte| byte.is_ascii_alphabetic() || byte == b'_')
        && bytes.all(|byte| byte.is_ascii_alphanumeric() || byte == b'_')
}

pub(super) fn positive<'de, D: Deserializer<'de>>(input: D) -> Result<f64, D::Error> {
    positive_number(f64::deserialize(input)?)
}

pub(super) fn optional_positive<'de, D: Deserializer<'de>>(
    input: D,
) -> Result<Option<f64>, D::Error> {
    Option::<f64>::deserialize(input)?
        .map(positive_number)
        .transpose()
}

fn positive_number<E: Error>(value: f64) -> Result<f64, E> {
    if value.is_finite() && value > 0.0 {
        Ok(value)
    } else {
        Err(E::custom("expected a finite positive number"))
    }
}

pub(super) fn nonnegative<'de, D: Deserializer<'de>>(input: D) -> Result<f64, D::Error> {
    let value = f64::deserialize(input)?;
    if value.is_finite() && value >= 0.0 {
        Ok(value)
    } else {
        Err(D::Error::custom("expected a finite nonnegative number"))
    }
}

pub(super) fn sweep_angle<'de, D: Deserializer<'de>>(input: D) -> Result<f64, D::Error> {
    let value = positive(input)?;
    if value <= 360.0 {
        Ok(value)
    } else {
        Err(D::Error::custom("expected an angle of at most 360 degrees"))
    }
}

pub(super) fn countersink_angle<'de, D: Deserializer<'de>>(input: D) -> Result<f64, D::Error> {
    let value = positive(input)?;
    if value < 180.0 {
        Ok(value)
    } else {
        Err(D::Error::custom("expected an angle below 180 degrees"))
    }
}

pub(super) fn object_ids<'de, D: Deserializer<'de>>(input: D) -> Result<Vec<String>, D::Error> {
    let ids = Vec::<String>::deserialize(input)?;
    if !(1..=32).contains(&ids.len()) {
        return Err(D::Error::custom("supply 1 to 32 object IDs"));
    }
    let mut seen = HashSet::with_capacity(ids.len());
    if ids.iter().any(|id| !valid_id(id) || !seen.insert(id)) {
        return Err(D::Error::custom("object IDs must be nonempty and distinct"));
    }
    Ok(ids)
}

#[cfg(test)]
mod tests {
    use serde_json::{from_value, json, to_value};

    use crate::rpc::{
        mechanical::CreateHole,
        part::{MakeCompound, RevolveShape},
    };

    #[test]
    fn validates_part_requests_before_serializing_the_bridge_payload() {
        let revolve = |angle| {
            json!({
                "document_id": "Doc", "object_id": "Sketch",
                "direction": { "x": 0.0, "y": 0.0, "z": 1.0 }, "angle_deg": angle
            })
        };
        for invalid in [0.0, 361.0] {
            assert!(from_value::<RevolveShape>(revolve(invalid)).is_err());
        }
        let valid = from_value::<RevolveShape>(revolve(360.0)).unwrap();
        assert_eq!(to_value(valid).unwrap()["solid"], true);
        assert!(
            from_value::<MakeCompound>(json!({
                "document_id": "Doc", "object_ids": ["Box", "Box"]
            }))
            .is_err()
        );
    }

    #[test]
    fn validates_nested_and_optional_hole_dimensions() {
        let mut hole = json!({
            "document_id": "Doc", "body_id": "Body", "sketch_id": "Sketch", "diameter_mm": 4.0,
            "recess": { "kind": "countersink", "diameter_mm": 8.0, "angle_deg": 179.5 }
        });
        let valid = from_value::<CreateHole>(hole.clone()).unwrap();
        assert!(to_value(valid).unwrap().get("depth_mm").is_none());
        hole["depth_mm"] = json!(0.0);
        assert!(from_value::<CreateHole>(hole.clone()).is_err());
        hole["depth_mm"] = json!(4.0);
        hole["recess"]["angle_deg"] = json!(180.0);
        assert!(from_value::<CreateHole>(hole).is_err());
    }
}
