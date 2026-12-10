use anyhow::{Context, ensure};
use serde::{Deserialize, Serialize};

#[derive(Deserialize, Serialize)]
#[serde(try_from = "String")]
pub(super) struct MotionBlock(Vec<Move>);

#[derive(Serialize)]
struct Move {
    code: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    x: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    y: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    z: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    feed_mm_min: Option<f64>,
}

impl TryFrom<String> for MotionBlock {
    type Error = anyhow::Error;

    fn try_from(text: String) -> Result<Self, Self::Error> {
        ensure!(text.len() <= 8192, "custom motion is limited to 8192 bytes");
        let moves: Vec<_> = text
            .lines()
            .enumerate()
            .filter(|(_, line)| !line.trim().is_empty())
            .map(|(index, line)| {
                Move::parse(line)
                    .map_err(|error| anyhow::anyhow!("custom motion line {}: {error}", index + 1))
            })
            .collect::<Result<_, _>>()?;
        ensure!(
            (3..=128).contains(&moves.len())
                && moves.first().is_some_and(Move::vertical_rapid)
                && moves.last().is_some_and(Move::vertical_rapid),
            "use 3 to 128 moves starting and ending with G0 Z"
        );
        let (mut x_known, mut y_known, mut cuts) = (false, false, false);
        for movement in &moves {
            if movement.code == "G1" {
                ensure!(
                    x_known && y_known,
                    "position X and Y with G0 before feeding"
                );
                cuts = true;
            }
            x_known |= movement.x.is_some();
            y_known |= movement.y.is_some();
        }
        ensure!(cuts, "include at least one G1 feed move");
        Ok(Self(moves))
    }
}

impl Move {
    fn parse(line: &str) -> anyhow::Result<Self> {
        let mut words = line.split_ascii_whitespace();
        let code = match words.next() {
            Some("G0") => "G0",
            Some("G1") => "G1",
            _ => anyhow::bail!("use only G0 and G1"),
        };
        let mut movement = Self {
            code,
            x: None,
            y: None,
            z: None,
            feed_mm_min: None,
        };
        for word in words {
            let (axis, number) = word.split_at_checked(1).context("invalid motion word")?;
            let target = match axis {
                "X" => &mut movement.x,
                "Y" => &mut movement.y,
                "Z" => &mut movement.z,
                "F" if code == "G1" => &mut movement.feed_mm_min,
                _ => anyhow::bail!("use X, Y, Z and an F word on G1 only"),
            };
            ensure!(target.is_none(), "repeat no motion word within a line");
            let value: f64 = number.parse().context("use a numeric motion value")?;
            ensure!(
                value.abs() <= 1e6,
                "motion values must be finite and bounded"
            );
            *target = Some(value);
        }
        ensure!(
            (movement.x.is_some() || movement.y.is_some() || movement.z.is_some())
                && (code == "G0" || movement.feed_mm_min.is_some_and(|feed| feed >= 0.01)),
            "supply an axis on every move and an explicit F of at least 0.01 mm/min on G1"
        );
        Ok(movement)
    }

    fn vertical_rapid(&self) -> bool {
        self.code == "G0" && self.x.is_none() && self.y.is_none() && self.z.is_some()
    }
}
