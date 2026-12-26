//! The names of the fields a struct declares, which serde gives to a deserializer. The contract
//! wants every unknown query parameter listed, and serde would stop at the first.

use serde::de::value::Error;
use serde::de::{Deserialize, Deserializer, Error as _, Visitor};
use serde::forward_to_deserialize_any;

/// The names of the fields of `T`; none when it is not a plain struct (one with a flattened field,
/// for example), and then every parameter is unknown.
pub(super) fn declared_fields<'de, T: Deserialize<'de>>() -> &'static [&'static str] {
    let mut declared: &'static [&'static str] = &[];
    // It never succeeds: only the names it was asked for matter.
    let _ = T::deserialize(FieldNames(&mut declared));
    declared
}

struct FieldNames<'n>(&'n mut &'static [&'static str]);

impl<'de> Deserializer<'de> for FieldNames<'_> {
    type Error = Error;

    fn deserialize_struct<V: Visitor<'de>>(
        self,
        _name: &'static str,
        fields: &'static [&'static str],
        _visitor: V,
    ) -> Result<V::Value, Error> {
        *self.0 = fields;
        Err(Error::custom("only the names of the fields are read"))
    }

    fn deserialize_any<V: Visitor<'de>>(self, _visitor: V) -> Result<V::Value, Error> {
        Err(Error::custom("not a struct"))
    }

    forward_to_deserialize_any! {
        bool i8 i16 i32 i64 i128 u8 u16 u32 u64 u128 f32 f64 char str string bytes byte_buf option
        unit unit_struct newtype_struct seq tuple tuple_struct map enum identifier ignored_any
    }
}
